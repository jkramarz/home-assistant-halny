"""Access the HALNy web interface."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
import logging
import math
import re
from threading import Lock
from urllib.parse import quote
from zlib import crc32

import requests

_LOGGER = logging.getLogger(__name__)
_LOGIN_PAGE = "/cgi-bin/login.asp"
_LOGIN = "/cgi-bin/check_auth.json"
_WAN = "/cgi-bin/sta-network.asp"
_LOGOUT = "/cgi-bin/logout.cgi"
_MANAGEMENT = "/cgi-bin/mag-reset.asp"
_VOIP_IDLE = "/cgi-bin/getvoipidle.asp"
_TIMEOUT = (4, 6)
_PON_INFO = re.compile(
    r"function\s+PonInfoClass\s*\(\s*\)\s*\{(.*?)"
    r"\bvar\s+PonInfo\s*=\s*new\s+PonInfoClass\s*\(",
    re.DOTALL,
)
_ASSIGNMENT = re.compile(
    r"""^\s*(?:var\s+|this\.)(\w+)\s*=\s*(['"])([^'"\r\n]*)\2\s*;""",
    re.MULTILINE,
)
_REBOOT_FORM = re.compile(r'<form\b[^>]*\bid="ResetForm"[^>]*>(.*?)</form>', re.DOTALL)
_CUC_SUPPORT = re.compile(r'\bname="isCUCSupport"\s+value="([01])"')


class HalnyError(Exception):
    """The device request failed."""


class AuthenticationError(HalnyError):
    """The device rejected the credentials."""


class LoginBusyError(HalnyError):
    """The device has an active session or a temporary login lock."""


class UnsupportedPageError(HalnyError):
    """The device did not return the expected web page."""


@dataclass(frozen=True)
class GponStatus:
    """The GPON and laser readings from one poll."""

    link_status: str
    tx_power: float | None
    rx_power: float | None
    voltage: float | None
    current: float | None
    temperature: int | None


def _raw_number(fields: dict[str, str], key: str) -> int | None:
    """Read an unsigned 16-bit laser diagnostic register."""
    value = fields.get(key, "")
    if not re.fullmatch(r"[0-9]{1,5}", value):
        return None
    number = int(value)
    return number if number <= 65535 else None


def _optical_power(raw: int | None) -> float | None:
    """Convert 0.1 microwatt units to dBm as shown on the WAN page."""
    if not raw:
        return None
    return math.floor(100 * math.log10(raw / 10000) + 0.5) / 10


def parse_wan_status(page: str) -> GponStatus:
    """Read the values embedded by the firmware without running its JavaScript."""
    match = _PON_INFO.search(page)
    if not match:
        raise UnsupportedPageError("HALNy did not return its GPON WAN status page")

    fields: dict[str, str] = {}
    for key, _, value in _ASSIGNMENT.findall(match[1]):
        # The first assignments initialize the object. Later ones are conditional.
        fields.setdefault(key, value)

    traffic = fields.get("trafficstate", "").lower()
    link = fields.get("LinkSta")
    if link not in {"0", "1", "2"} or not traffic:
        raise UnsupportedPageError("HALNy did not return the expected GPON link fields")

    pon_state = "up" if traffic == "up" else fields.get("PonState")
    link_status = {"up": "online", "connecting": "connecting"}.get(pon_state, "offline")

    voltage = _raw_number(fields, "SupplyVoltage")
    current = _raw_number(fields, "TxBiasCurrent")
    raw_temp = _raw_number(fields, "Temperature")
    temperature = None
    if raw_temp is not None:
        magnitude = raw_temp if raw_temp < 32768 else 65536 - raw_temp
        temperature = (magnitude + 128) // 256
        if raw_temp >= 32768:
            temperature = -temperature

    return GponStatus(
        link_status=link_status,
        tx_power=_optical_power(_raw_number(fields, "TxPower")) if link != "0" else None,
        rx_power=_optical_power(_raw_number(fields, "RxPower")) if link != "0" else None,
        voltage=voltage / 10 if voltage is not None else None,
        current=current * 2 / 1000 if current is not None else None,
        temperature=temperature,
    )


class HalnyClient:
    """Use one short-lived router login per operation."""

    def __init__(self, host: str, username: str, password: str) -> None:
        """Store the address and credentials."""
        self.base_url = f"http://{host}"
        self._username = username
        self._password = password
        self._session_lock = Lock()

    def fetch(self) -> GponStatus:
        """Sign in, read WAN status, and sign out."""
        with self._authenticated_session() as (session, headers):
            response = session.get(
                self.base_url + _WAN,
                headers=headers,
                timeout=_TIMEOUT,
                allow_redirects=False,
            )
            response.raise_for_status()
            return parse_wan_status(response.text)

    def reboot(self) -> None:
        """Submit Device Management's Reboot form once."""
        with self._authenticated_session() as (session, headers):
            management_url = self.base_url + _MANAGEMENT
            page = session.get(
                management_url, headers=headers, timeout=_TIMEOUT, allow_redirects=False
            )
            page.raise_for_status()
            form = _REBOOT_FORM.search(page.text)
            support = _CUC_SUPPORT.search(form[1]) if form else None
            if not support:
                raise UnsupportedPageError("HALNy did not return the expected Reboot form")

            headers["Referer"] = management_url
            self._check_voip_idle(session, headers)

            data = {"rebootflag": "1", "restoreFlag": "1", "isCUCSupport": support[1]}
            # The web UI adds the CRC-32 of the ordered form names and values.
            checksum_input = "".join(name + value for name, value in data.items())
            checksum = crc32(checksum_input.encode("ascii"))
            try:
                response = session.post(
                    management_url,
                    headers={
                        **headers,
                        "Origin": self.base_url,
                        "Cookie": f"{headers['Cookie']}; EBOOVALUE={checksum:x}",
                    },
                    data=data,
                    timeout=_TIMEOUT,
                    allow_redirects=False,
                )
            except requests.RequestException:
                raise HalnyError(
                    "HALNy did not confirm the reboot request. It may already be restarting."
                ) from None
            if not 200 <= response.status_code < 300 or 'id="loginui"' in response.text:
                raise HalnyError("HALNy did not confirm the reboot request")

    def _check_voip_idle(self, session: requests.Session, headers: dict[str, str]) -> None:
        """Honor the device's active-call check before rebooting."""
        response = session.get(
            self.base_url + _VOIP_IDLE,
            headers={**headers, "X-Requested-With": "XMLHttpRequest"},
            timeout=_TIMEOUT,
            allow_redirects=False,
        )
        response.raise_for_status()
        try:
            result = response.json()
        except ValueError:
            raise HalnyError("HALNy did not return its VoIP call status") from None
        idle = str(result.get("voipIdle")) if isinstance(result, dict) else None
        if idle == "0":
            raise HalnyError("End the active HALNy VoIP call before rebooting")
        if idle != "1":
            raise HalnyError("HALNy did not return its VoIP call status")

    @contextmanager
    def _authenticated_session(self) -> Iterator[tuple[requests.Session, dict[str, str]]]:
        """Serialize polling and reboot because the ONT allows one login."""
        try:
            with self._session_lock, requests.Session() as session:
                session.trust_env = False
                token = self._login(session)
                headers = {
                    "Cookie": f"ecntToken={quote(token, safe='@*_+-./')}",
                    "Referer": self.base_url + "/cgi-bin/content.asp",
                }
                try:
                    yield session, headers
                finally:
                    self._logout(session, headers)
        except requests.RequestException:
            raise HalnyError("HTTP request to HALNy failed") from None

    def _login(self, session: requests.Session) -> str:
        """Submit the same form as the normal HALNy login page."""
        response = session.post(
            self.base_url + _LOGIN,
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Cookie": "loginTimes=0",
                "Origin": self.base_url,
                "Referer": self.base_url + _LOGIN_PAGE,
                "X-Requested-With": "XMLHttpRequest",
            },
            data={
                "username": self._username,
                "password": self._password,
                "Language_Flag": "0",
                "selectLanguage": "English",
            },
            timeout=_TIMEOUT,
            allow_redirects=False,
        )
        response.raise_for_status()
        try:
            result = response.json()
        except ValueError:
            raise UnsupportedPageError("HALNy did not return a login response") from None
        if not isinstance(result, dict):
            raise UnsupportedPageError("HALNy did not return a login response")
        if str(result.get("Locked")) == "1" or str(result.get("Logged")) in {"1", "2"}:
            raise LoginBusyError("HALNy login is temporarily busy or locked")
        privilege = str(result.get("Privilege"))
        if privilege == "0":
            raise AuthenticationError("HALNy rejected the username or password")
        token = result.get("ecntToken")
        if privilege not in {"1", "2"} or not isinstance(token, str) or not token:
            raise UnsupportedPageError("HALNy did not return a session token")
        return token

    def _logout(self, session: requests.Session, headers: dict[str, str]) -> None:
        """Close only the web session opened by this operation."""
        try:
            response = session.get(
                self.base_url + _LOGOUT,
                headers=headers,
                timeout=_TIMEOUT,
                allow_redirects=False,
            )
            response.raise_for_status()
        except requests.RequestException:
            _LOGGER.debug("HALNy did not confirm logout")
