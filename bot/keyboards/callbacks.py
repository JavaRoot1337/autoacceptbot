from aiogram.filters.callback_data import CallbackData


class NavCB(CallbackData, prefix="nav"):
    screen: str
    id: int = 0
    arg: str = ""


class ChanActCB(CallbackData, prefix="ca"):
    chat_id: int
    action: str
    val: str = ""


class ProtCB(CallbackData, prefix="pr"):
    chat_id: int
    action: str
    val: str = ""


class WelCB(CallbackData, prefix="wl"):
    chat_id: int
    action: str
    step: int = 0
    var: str = "A"


class LinkCB(CallbackData, prefix="lk"):
    chat_id: int
    link_id: int
    action: str
    val: str = ""


class BcCB(CallbackData, prefix="bc"):
    action: str
    id: int = 0
    val: str = ""


class StatCB(CallbackData, prefix="st"):
    period: str
    chat_id: int = 0
    action: str = "view"


class AdmCB(CallbackData, prefix="ad"):
    action: str
    target: int = 0
    val: str = ""


class SetCB(CallbackData, prefix="gs"):
    action: str
    val: str = ""


class ListCB(CallbackData, prefix="ls"):
    kind: str  # bl | wl
    action: str
    id: int = 0


class UserCapCB(CallbackData, prefix="uc"):
    req_id: int
    ans: str


class UserOpCB(CallbackData, prefix="uo"):
    req_id: int


class UserByeCB(CallbackData, prefix="ub"):
    chat_id: int
    reason: str
