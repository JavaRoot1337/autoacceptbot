from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.database.repositories.admin import AdminRecord
from bot.database.repositories.channels import Channel
from bot.database.repositories.links import InviteLinkRecord
from bot.database.repositories.templates import TemplateRecord
from bot.keyboards.callbacks import (
    AdmCB,
    BcCB,
    ChanActCB,
    LinkCB,
    ListCB,
    NavCB,
    ProtCB,
    SetCB,
    StatCB,
    WelCB,
)
from bot.middlewares.auth import has_perm
from bot.texts.ru import CAPTCHA_TYPE_LABELS, PERM_LABELS


def _back_menu_row(back_screen: str, back_id: int = 0, back_text: str = "Назад") -> list[InlineKeyboardButton]:
    return [
        InlineKeyboardButton(
            text=back_text,
            callback_data=NavCB(screen=back_screen, id=back_id).pack(),
        ),
        InlineKeyboardButton(
            text="В меню",
            callback_data=NavCB(screen="menu").pack(),
        ),
    ]


def kb_cancel(back_screen: str, back_id: int = 0, back_arg: str = "") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data=NavCB(screen=back_screen, id=back_id, arg=back_arg).pack(),
                )
            ]
        ]
    )


def kb_main_menu(
    channels_count: int,
    is_owner: bool,
    admin_record: AdminRecord | None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    top_row: list[InlineKeyboardButton] = []
    if has_perm(is_owner, admin_record, "channels") or has_perm(is_owner, admin_record, "requests"):
        top_row.append(
            InlineKeyboardButton(
                text=f"Каналы ({channels_count})",
                callback_data=NavCB(screen="chs").pack(),
            )
        )
    if has_perm(is_owner, admin_record, "stats"):
        top_row.append(
            InlineKeyboardButton(text="Статистика", callback_data=NavCB(screen="stats").pack())
        )
    if top_row:
        rows.append(top_row)

    mid_row: list[InlineKeyboardButton] = []
    if has_perm(is_owner, admin_record, "broadcast"):
        mid_row.append(
            InlineKeyboardButton(text="Рассылка", callback_data=NavCB(screen="bc").pack())
        )
    if has_perm(is_owner, admin_record, "channels") or has_perm(is_owner, admin_record, "stats"):
        mid_row.append(
            InlineKeyboardButton(text="Ссылки", callback_data=NavCB(screen="links_all").pack())
        )
    if mid_row:
        rows.append(mid_row)

    if has_perm(is_owner, admin_record, "requests"):
        rows.append(
            [
                InlineKeyboardButton(
                    text="Чёрный / Белый список",
                    callback_data=NavCB(screen="lists").pack(),
                )
            ]
        )

    if is_owner:
        rows.append(
            [
                InlineKeyboardButton(text="Админы", callback_data=NavCB(screen="admins").pack()),
                InlineKeyboardButton(text="Настройки", callback_data=NavCB(screen="settings").pack()),
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_channels_list(channels: list[Channel]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for ch in channels:
        dot = "○" if ch.mode == "hold" else "●"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{dot} {ch.title[:32]}",
                    callback_data=NavCB(screen="ch", id=ch.chat_id).pack(),
                )
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="Обновить список", callback_data=NavCB(screen="chs_sync").pack())]
    )
    rows.append([InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="menu").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_channel_card(chat_id: int, buf_count: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Режим приёма",
                    callback_data=NavCB(screen="ch_mode", id=chat_id).pack(),
                ),
                InlineKeyboardButton(
                    text="Задержка и график",
                    callback_data=NavCB(screen="ch_sched", id=chat_id).pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Капча",
                    callback_data=NavCB(screen="ch_cap", id=chat_id).pack(),
                ),
                InlineKeyboardButton(
                    text="Обязательная подписка",
                    callback_data=NavCB(screen="ch_op", id=chat_id).pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Приветствие и воронка",
                    callback_data=NavCB(screen="ch_wel", id=chat_id).pack(),
                ),
                InlineKeyboardButton(
                    text="Фильтры и анти-рейд",
                    callback_data=NavCB(screen="ch_flt", id=chat_id).pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Ссылки канала",
                    callback_data=NavCB(screen="ch_links", id=chat_id).pack(),
                ),
                InlineKeyboardButton(
                    text="Статистика канала",
                    callback_data=StatCB(period="7d", chat_id=chat_id).pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Буфер заявок ({buf_count})",
                    callback_data=NavCB(screen="ch_buf", id=chat_id).pack(),
                ),
                InlineKeyboardButton(
                    text="Отключить канал",
                    callback_data=ChanActCB(chat_id=chat_id, action="disable").pack(),
                ),
            ],
            _back_menu_row("chs", back_text="К списку"),
        ]
    )


def kb_channel_mode(ch: Channel) -> InlineKeyboardMarkup:
    def _lbl(mode: str, title: str) -> str:
        return f"● {title}" if ch.mode == mode else title

    h_lim = f"{ch.hourly_limit}" if ch.hourly_limit > 0 else "Выкл"
    d_lim = f"{ch.daily_limit}" if ch.daily_limit > 0 else "Выкл"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=_lbl("instant", "Мгновенный"),
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="mode", val="instant").pack(),
                ),
                InlineKeyboardButton(
                    text=_lbl("delay", "Отложенный"),
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="mode", val="delay").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_lbl("hold", "Пауза (буфер)"),
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="mode", val="hold").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Лимит в час: {h_lim}",
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="hlim").pack(),
                ),
                InlineKeyboardButton(
                    text=f"Лимит в сутки: {d_lim}",
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="dlim").pack(),
                ),
            ],
            _back_menu_row("ch", ch.chat_id),
        ]
    )


def kb_channel_schedule(ch: Channel) -> InlineKeyboardMarkup:
    wh_state = "Вкл" if ch.work_hours.get("enabled") else "Выкл"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Изменить задержку",
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="delay_set").pack(),
                ),
                InlineKeyboardButton(
                    text="Сбросить задержку",
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="delay_rst").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Окно работы: {wh_state}",
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="wh_tog").pack(),
                ),
                InlineKeyboardButton(
                    text="Задать часы",
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="wh_set").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Часовой пояс: {ch.timezone}",
                    callback_data=ChanActCB(chat_id=ch.chat_id, action="tz_set").pack(),
                )
            ],
            _back_menu_row("ch", ch.chat_id),
        ]
    )


def kb_channel_captcha(ch: Channel) -> InlineKeyboardMarkup:
    cap = ch.captcha
    enabled = bool(cap.get("enabled", False))
    ctype = CAPTCHA_TYPE_LABELS.get(str(cap.get("type", "button")), "1 кнопка")
    timeout_m = max(1, int(cap.get("timeout_sec", 600)) // 60)
    t_act = "Напомнить и откл." if cap.get("timeout_action") == "remind_decline" else "Отклонить"
    autodel = "Вкл" if int(cap.get("auto_delete_sec", 5)) > 0 else "Выкл"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Выключить капчу" if enabled else "Включить капчу",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="cap_tog").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Тип: {ctype}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="cap_type").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Таймаут: {timeout_m} мин",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="cap_to").pack(),
                ),
                InlineKeyboardButton(
                    text=f"По таймауту: {t_act}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="cap_tact").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Автоудаление: {autodel}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="cap_del").pack(),
                )
            ],
            _back_menu_row("ch", ch.chat_id),
        ]
    )


def kb_channel_op(ch: Channel) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="Выключить ОП" if ch.op_enabled else "Включить ОП",
                callback_data=ProtCB(chat_id=ch.chat_id, action="op_tog").pack(),
            ),
            InlineKeyboardButton(
                text="Добавить канал ОП",
                callback_data=ProtCB(chat_id=ch.chat_id, action="op_add").pack(),
            ),
        ]
    ]
    for idx, sp in enumerate(ch.op_channels):
        title = str(sp.get("title", sp.get("chat_id", "")))[:24]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"Удалить: {title}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="op_rm", val=str(idx)).pack(),
                )
            ]
        )
    bypass = "Пропускать" if ch.op_bypass_on_error else "Держать"
    rows.append(
        [
            InlineKeyboardButton(
                text=f"При ошибке прав: {bypass}",
                callback_data=ProtCB(chat_id=ch.chat_id, action="op_err").pack(),
            )
        ]
    )
    rows.append(_back_menu_row("ch", ch.chat_id))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_channel_filters(ch: Channel) -> InlineKeyboardMarkup:
    ar = ch.antiraid
    flt = ch.filters
    ar_on = "Вкл" if ar.get("enabled", True) else "Выкл"
    ar_act = "Капча" if ar.get("action") == "captcha" else "Пауза"
    req_un = "Откл." if flt.get("require_username") else "Пропуск"
    sw_cnt = len(flt.get("stop_words", [])) + len(flt.get("regex_patterns", []))
    scripts = "Блок" if flt.get("block_foreign_scripts") else "Выкл"
    cd = int(flt.get("cooldown_max", 0))
    cd_lbl = f"{cd} / 24ч" if cd > 0 else "Выкл"
    flt_act = "Буфер" if flt.get("action") == "hold" else "Отклонять"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Анти-рейд: {ar_on}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="ar_tog").pack(),
                ),
                InlineKeyboardButton(
                    text=f"Порог: {ar.get('threshold', 50)} / {ar.get('window_sec', 60)}с",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="ar_thr").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"При рейде: {ar_act}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="ar_act").pack(),
                ),
                InlineKeyboardButton(
                    text=f"Без @username: {req_un}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="flt_un").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Стоп-слова ({sw_cnt})",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="flt_sw").pack(),
                ),
                InlineKeyboardButton(
                    text=f"Алфавиты: {scripts}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="flt_scr").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Кулдаун: {cd_lbl}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="flt_cd").pack(),
                ),
                InlineKeyboardButton(
                    text=f"Фильтр -> {flt_act}",
                    callback_data=ProtCB(chat_id=ch.chat_id, action="flt_act").pack(),
                ),
            ],
            _back_menu_row("ch", ch.chat_id),
        ]
    )


def kb_channel_buffer(chat_id: int, count: int) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if count > 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"Принять все ({count})",
                    callback_data=ChanActCB(chat_id=chat_id, action="buf_all").pack(),
                ),
                InlineKeyboardButton(
                    text="Принять N штук",
                    callback_data=ChanActCB(chat_id=chat_id, action="buf_n").pack(),
                ),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"Отклонить все ({count})",
                    callback_data=ChanActCB(chat_id=chat_id, action="buf_dec").pack(),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="Обновить",
                callback_data=NavCB(screen="ch_buf", id=chat_id).pack(),
            )
        ]
    )
    rows.append(_back_menu_row("ch", chat_id))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_channel_welcome(
    ch: Channel,
    tpl_a: TemplateRecord | None,
    funnel_count: int,
    bye_tpl: TemplateRecord | None,
) -> InlineKeyboardMarkup:
    a_on = tpl_a.is_active if tpl_a else True
    bye_on = "Вкл" if (bye_tpl and bye_tpl.is_active) else "Выкл"
    ab_on = "Вкл" if ch.ab_welcome_enabled else "Выкл"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Изменить приветствие",
                    callback_data=WelCB(chat_id=ch.chat_id, action="edit", step=0, var="A").pack(),
                ),
                InlineKeyboardButton(
                    text="Тест в ЛС",
                    callback_data=WelCB(chat_id=ch.chat_id, action="test", step=0, var="A").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="URL-кнопки",
                    callback_data=WelCB(chat_id=ch.chat_id, action="btns", step=0, var="A").pack(),
                ),
                InlineKeyboardButton(
                    text=f"A/B тест: {ab_on}",
                    callback_data=WelCB(chat_id=ch.chat_id, action="ab_menu").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Цепочка дожима ({funnel_count})",
                    callback_data=WelCB(chat_id=ch.chat_id, action="funnel").pack(),
                ),
                InlineKeyboardButton(
                    text=f"Прощание: {bye_on}",
                    callback_data=WelCB(chat_id=ch.chat_id, action="bye_menu").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Выключить приветствие" if a_on else "Включить приветствие",
                    callback_data=WelCB(chat_id=ch.chat_id, action="tog_a").pack(),
                )
            ],
            _back_menu_row("ch", ch.chat_id),
        ]
    )


def kb_welcome_ab(ch: Channel) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Выключить A/B" if ch.ab_welcome_enabled else "Включить A/B",
                    callback_data=WelCB(chat_id=ch.chat_id, action="ab_tog").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="Изменить вариант B",
                    callback_data=WelCB(chat_id=ch.chat_id, action="edit", step=0, var="B").pack(),
                ),
                InlineKeyboardButton(
                    text="Кнопки варианта B",
                    callback_data=WelCB(chat_id=ch.chat_id, action="btns", step=0, var="B").pack(),
                ),
            ],
            _back_menu_row("ch_wel", ch.chat_id),
        ]
    )


def kb_funnel(chat_id: int, steps: list[TemplateRecord]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for st in steps:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"Удалить шаг {st.step_order}",
                    callback_data=WelCB(chat_id=chat_id, action="fn_rm", step=st.id).pack(),
                )
            ]
        )
    if len(steps) < 5:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Добавить шаг",
                    callback_data=WelCB(chat_id=chat_id, action="fn_add").pack(),
                )
            ]
        )
    rows.append(_back_menu_row("ch_wel", chat_id))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_bye_menu(chat_id: int, bye_tpl: TemplateRecord | None) -> InlineKeyboardMarkup:
    is_on = bool(bye_tpl and bye_tpl.is_active)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Выключить" if is_on else "Включить",
                    callback_data=WelCB(chat_id=chat_id, action="bye_tog").pack(),
                ),
                InlineKeyboardButton(
                    text="Задать текст / медиа",
                    callback_data=WelCB(chat_id=chat_id, action="edit", step=-1, var="A").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="URL-кнопки",
                    callback_data=WelCB(chat_id=chat_id, action="btns", step=-1, var="A").pack(),
                )
            ],
            _back_menu_row("ch_wel", chat_id),
        ]
    )


def kb_links_list(chat_id: int, links: list[InviteLinkRecord]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if chat_id != 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Создать ссылку",
                    callback_data=LinkCB(chat_id=chat_id, link_id=0, action="new").pack(),
                )
            ]
        )
    for idx, ln in enumerate(links[:15], start=1):
        status = " (отозв.)" if ln.is_revoked else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{idx}. {ln.name[:24]}{status}",
                    callback_data=LinkCB(chat_id=ln.chat_id, link_id=ln.id, action="view").pack(),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="Экспорт CSV",
                callback_data=LinkCB(chat_id=chat_id, link_id=0, action="csv").pack(),
            )
        ]
    )
    if chat_id != 0:
        rows.append(_back_menu_row("ch", chat_id))
    else:
        rows.append([InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="menu").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_link_card(link: InviteLinkRecord) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text="Показать URL",
                callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="url").pack(),
            )
        ],
        [
            InlineKeyboardButton(
                text="Задать бюджет",
                callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="budget").pack(),
            ),
            InlineKeyboardButton(
                text="Правила ссылки",
                callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="rules").pack(),
            ),
        ],
        [
            InlineKeyboardButton(
                text="Своё приветствие",
                callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="wel").pack(),
            ),
            InlineKeyboardButton(
                text="Лимит и авто-отзыв",
                callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="limit").pack(),
            ),
        ],
    ]
    if not link.is_revoked:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Отозвать ссылку",
                    callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="revoke").pack(),
                )
            ]
        )
    rows.append(_back_menu_row("ch_links", link.chat_id))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_link_rules(link: InviteLinkRecord) -> InlineKeyboardMarkup:
    ov = link.override_config
    mode_lbl = ov.get("mode", "По каналу")
    cap_lbl = "Вкл" if ov.get("captcha_enabled") is True else ("Выкл" if ov.get("captcha_enabled") is False else "По каналу")
    op_lbl = "Вкл" if ov.get("op_enabled") is True else ("Выкл" if ov.get("op_enabled") is False else "По каналу")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Режим: {mode_lbl}",
                    callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="ov_mode").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Капча: {cap_lbl}",
                    callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="ov_cap").pack(),
                ),
                InlineKeyboardButton(
                    text=f"ОП: {op_lbl}",
                    callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="ov_op").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Сбросить правила",
                    callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="ov_rst").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="Назад",
                    callback_data=LinkCB(chat_id=link.chat_id, link_id=link.id, action="view").pack(),
                )
            ],
        ]
    )


def kb_bc_step1(total_reachable: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Вся база ({total_reachable})",
                    callback_data=BcCB(action="seg", val="all").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="По каналу",
                    callback_data=BcCB(action="pick_ch").pack(),
                ),
                InlineKeyboardButton(
                    text="По ссылке",
                    callback_data=BcCB(action="pick_ln").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Только подписчики",
                    callback_data=BcCB(action="seg", val="subscribers").pack(),
                ),
                InlineKeyboardButton(
                    text="Отписавшиеся",
                    callback_data=BcCB(action="seg", val="left").pack(),
                ),
            ],
            [InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="menu").pack())],
        ]
    )


def kb_bc_step2(delete_hours: int, silent: bool) -> InlineKeyboardMarkup:
    del_lbl = f"{delete_hours} ч" if delete_hours > 0 else "Выкл"
    sil_lbl = "Да" if silent else "Нет"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Добавить URL-кнопки",
                    callback_data=BcCB(action="btns").pack(),
                ),
                InlineKeyboardButton(
                    text="Тест себе в ЛС",
                    callback_data=BcCB(action="test").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Автоудаление: {del_lbl}",
                    callback_data=BcCB(action="autodel").pack(),
                ),
                InlineKeyboardButton(
                    text=f"Тихая отправка: {sil_lbl}",
                    callback_data=BcCB(action="silent").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Запустить рассылку",
                    callback_data=BcCB(action="launch").pack(),
                )
            ],
            [InlineKeyboardButton(text="Отмена", callback_data=NavCB(screen="menu").pack())],
        ]
    )


def kb_stats(period: str, chat_id: int, channels: list[Channel]) -> InlineKeyboardMarkup:
    periods = [("today", "Сегодня"), ("yesterday", "Вчера"), ("7d", "7 дней"), ("30d", "30 дней"), ("all", "Всё время")]
    p_row = [
        InlineKeyboardButton(
            text=f"● {lbl}" if period == code else lbl,
            callback_data=StatCB(period=code, chat_id=chat_id, action="view").pack(),
        )
        for code, lbl in periods[:3]
    ]
    p_row2 = [
        InlineKeyboardButton(
            text=f"● {lbl}" if period == code else lbl,
            callback_data=StatCB(period=code, chat_id=chat_id, action="view").pack(),
        )
        for code, lbl in periods[3:]
    ]
    ch_lbl = "Все" if chat_id == 0 else next((c.title[:18] for c in channels if c.chat_id == chat_id), str(chat_id))
    return InlineKeyboardMarkup(
        inline_keyboard=[
            p_row,
            p_row2,
            [
                InlineKeyboardButton(
                    text=f"Фильтр по каналу: {ch_lbl}",
                    callback_data=StatCB(period=period, chat_id=chat_id, action="cycle_ch").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="Экспорт CSV",
                    callback_data=StatCB(period=period, chat_id=chat_id, action="csv").pack(),
                ),
                InlineKeyboardButton(
                    text="Экспорт JSON",
                    callback_data=StatCB(period=period, chat_id=chat_id, action="json").pack(),
                ),
            ],
            _back_menu_row("menu", back_text="Назад"),
        ]
    )


def kb_settings(report_on: bool, backup_on: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Автоотчёт: {'Вкл' if report_on else 'Выкл'}",
                    callback_data=SetCB(action="rep_tog").pack(),
                ),
                InlineKeyboardButton(
                    text="Лог-чат",
                    callback_data=SetCB(action="log_chat").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Тихие часы",
                    callback_data=SetCB(action="quiet").pack(),
                ),
                InlineKeyboardButton(
                    text="Бэкап БД сейчас",
                    callback_data=SetCB(action="backup_now").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"Автобэкап: {'Вкл' if backup_on else 'Выкл'}",
                    callback_data=SetCB(action="abackup_tog").pack(),
                )
            ],
            [InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="menu").pack())],
        ]
    )


def kb_lists_home() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Чёрный список (ЧС)",
                    callback_data=ListCB(kind="bl", action="view").pack(),
                ),
                InlineKeyboardButton(
                    text="Белый список (БС)",
                    callback_data=ListCB(kind="wl", action="view").pack(),
                ),
            ],
            [InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="menu").pack())],
        ]
    )


def kb_list_manage(kind: str) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text="Добавить (ID / @username)",
                callback_data=ListCB(kind=kind, action="add").pack(),
            ),
            InlineKeyboardButton(
                text="Удалить",
                callback_data=ListCB(kind=kind, action="rm").pack(),
            ),
        ]
    ]
    if kind == "bl":
        rows.append(
            [
                InlineKeyboardButton(
                    text="Импорт из .txt",
                    callback_data=ListCB(kind="bl", action="import").pack(),
                )
            ]
        )
    rows.append(_back_menu_row("lists"))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_admins_list(admins: list[AdminRecord]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="Добавить админа", callback_data=AdmCB(action="add").pack())]
    ]
    for adm in admins:
        name = adm.first_name or adm.username or str(adm.user_id)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{name} ({adm.user_id})",
                    callback_data=AdmCB(action="view", target=adm.user_id).pack(),
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="Назад", callback_data=NavCB(screen="menu").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_admin_card(adm: AdminRecord) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for code, title in PERM_LABELS.items():
        mark = "●" if code in adm.permissions else "○"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark} {title}",
                    callback_data=AdmCB(action="perm", target=adm.user_id, val=code).pack(),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="Доступ к каналам",
                callback_data=AdmCB(action="chans", target=adm.user_id).pack(),
            ),
            InlineKeyboardButton(
                text="Удалить админа",
                callback_data=AdmCB(action="del", target=adm.user_id).pack(),
            ),
        ]
    )
    rows.append(_back_menu_row("admins"))
    return InlineKeyboardMarkup(inline_keyboard=rows)
