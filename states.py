from aiogram.fsm.state import State, StatesGroup

class UserState(StatesGroup):
    set_description = State()
    set_username = State()
    submit_content = State()
    confirm_sending = State()
    preparing = State()
    send_msg_to_moderation = State()

class ModeratorState(StatesGroup):
    reject_reason = State()
    edit_caption = State()
