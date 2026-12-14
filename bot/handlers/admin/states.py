from aiogram.fsm.state import State, StatesGroup


class AdminStates(StatesGroup):

    waiting_delay = State()
    waiting_work_hours = State()
    waiting_timezone = State()
    waiting_hourly_limit = State()
    waiting_daily_limit = State()
    waiting_buffer_n = State()


    waiting_captcha_timeout = State()
    waiting_op_sponsor = State()
    waiting_antiraid_threshold = State()
    waiting_stop_words = State()
    waiting_cooldown = State()


    waiting_welcome_content = State()
    waiting_welcome_buttons = State()
    waiting_funnel_delay = State()
    waiting_funnel_content = State()


    waiting_link_name = State()
    waiting_link_budget = State()
    waiting_link_limit = State()


    waiting_list_add = State()
    waiting_list_remove = State()
    waiting_blacklist_import = State()


    waiting_bc_content = State()
    waiting_bc_buttons = State()
    waiting_bc_autodel = State()


    waiting_log_chat = State()
    waiting_quiet_hours = State()
    waiting_add_admin = State()
