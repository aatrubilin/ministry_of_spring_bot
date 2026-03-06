import asyncio
import logging
import random
from typing import Optional

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart, CommandObject
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select, func

from config import config
from database import init_db, SessionLocal
from models import User, GameState, Answer
from quiz_data import QUIZ_QUESTIONS

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=config.BOT_TOKEN)
dp = Dispatcher()

# Глобальная переменная для управления таймаутом
current_timeout_task: Optional[asyncio.Task] = None

async def get_game_state(session):
    result = await session.execute(select(GameState).where(GameState.id == 1))
    return result.scalar_one()

async def broadcast_question(question_index: int):
    """Рассылка вопроса всем зарегистрированным участницам с перемешанными ответами."""
    question = QUIZ_QUESTIONS[question_index]
    total_questions = len(QUIZ_QUESTIONS)
    
    async with SessionLocal() as session:
        users = await session.execute(select(User))
        for user in users.scalars():
            # Создаем список кортежей (индекс_оригинала, текст_ответа)
            options_with_indices = list(enumerate(question.options))
            random.shuffle(options_with_indices)
            
            kb = InlineKeyboardBuilder()
            for idx, opt in options_with_indices:
                # Передаем индекс вместо текста, чтобы не превысить лимит 64 байта
                kb.button(text=opt, callback_data=f"ans_{question_index}_{idx}")
            kb.adjust(1)
            
            try:
                await bot.send_message(
                    user.telegram_id, 
                    f"❓ *Вопрос {question_index + 1}/{total_questions}:*\n\n{question.text}",
                    reply_markup=kb.as_markup(),
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Failed to send to {user.telegram_id}: {e}")

async def finish_question():
    """Завершение текущего вопроса и переход к следующему."""
    global current_timeout_task
    if current_timeout_task:
        current_timeout_task.cancel()
        current_timeout_task = None

    async with SessionLocal() as session:
        state = await get_game_state(session)
        q_idx = state.current_question_index
        total_questions = len(QUIZ_QUESTIONS)
        correct_ans = QUIZ_QUESTIONS[q_idx].correct_option
        
        # Получаем топ-5 лидеров
        res = await session.execute(
            select(User.full_name, User.score)
            .order_by(User.score.desc())
            .limit(5)
        )
        leaders = res.all()
        leaderboard = "\n".join([f"🏆 {name}: {score}" for name, score in leaders])
        
        await bot.send_message(
            config.GROUP_ID,
            f"🏁 *Вопрос {q_idx + 1}/{total_questions} завершен!*\n"
            f"✅ Правильный ответ: *{correct_ans}*\n\n"
            f"*Текущие лидеры:*\n{leaderboard}",
            parse_mode="Markdown"
        )
        
        if q_idx + 1 < len(QUIZ_QUESTIONS):
            state.current_question_index += 1
            await session.commit()
            await asyncio.sleep(5)  # Пауза между вопросами
            await start_current_question()
        else:
            state.is_active = False
            await session.commit()
            
            # Финальный лидерборд
            res = await session.execute(select(User.full_name, User.score).order_by(User.score.desc()).limit(10))
            final_leaders = res.all()
            final_board = "\n".join([f"{i+1}. {name} — {score}" for i, (name, score) in enumerate(final_leaders)])
            
            # Отправляем сообщение в группу
            await bot.send_message(
                config.GROUP_ID, 
                f"🎉 *Викторина окончена!*\n\n*Итоговые результаты:*\n{final_board}\n\nПоздравляем всех дам с 8 марта! 🌷",
                parse_mode="Markdown"
            )
            
            msg_link = "https://t.me/+YCr68f7LSG9lOGJi"
            
            # Рассылка всем участникам в ЛС
            users_res = await session.execute(select(User))
            for user in users_res.scalars():
                try:
                    await bot.send_message(
                        user.telegram_id,
                        f"🏁 *Викторина завершена!*\n\nРезультаты опубликованы в группе:\n{msg_link}",
                        parse_mode="Markdown",
                        disable_web_page_preview=False
                    )
                except Exception as e:
                    logger.error(f"Failed to send final notify to {user.telegram_id}: {e}")

async def question_timeout_timer():
    """Таймаут 60 секунд на вопрос."""
    try:
        await asyncio.sleep(60)
        await finish_question()
    except asyncio.CancelledError:
        pass

async def start_current_question():
    global current_timeout_task
    async with SessionLocal() as session:
        state = await get_game_state(session)
        await broadcast_question(state.current_question_index)
        current_timeout_task = asyncio.create_task(question_timeout_timer())

@dp.message(CommandStart())
async def cmd_start(message: types.Message, command: CommandObject):
    # Регистрация только по deep link ?start=quiz
    if command.args != "quiz":
        return await message.answer("Для регистрации используйте специальную ссылку из группы!")

    async with SessionLocal() as session:
        state = await get_game_state(session)
        if state.is_active:
            return await message.answer("Игра уже началась, регистрация закрыта! 😔")

        user_stmt = select(User).where(User.telegram_id == message.from_user.id)
        user = (await session.execute(user_stmt)).scalar_one_or_none()

        if not user:
            new_user = User(
                telegram_id=message.from_user.id,
                full_name=message.from_user.full_name
            )
            session.add(new_user)
            await session.commit()

            # Получаем обновленный список всех участников
            all_users_stmt = select(User.full_name).order_by(User.id)
            all_users = (await session.execute(all_users_stmt)).scalars().all()
            user_list_text = "\n".join([f"{i+1}. {name}" for i, name in enumerate(all_users)])

            # Отправляем уведомление в общую группу
            await bot.send_message(
                config.GROUP_ID,
                f"🌸 *К нам присоединилась {message.from_user.full_name}!*\n\n"
                f"*Текущий список участниц ({len(all_users)}):*\n{user_list_text}",
                parse_mode="Markdown"
            )

            await message.answer("✅ Вы успешно зарегистрированы! Ждите команды администратора о начале игры в общей группе.")
        else:
            await message.answer("Вы уже зарегистрированы! 👍")


@dp.message(Command("list_questions"), F.from_user.id == config.ADMIN_ID)
async def cmd_list_questions(message: types.Message):
    """Вывод всех вопросов отдельными сообщениями для администратора."""
    await message.answer("📋 *Список всех вопросов викторины:*", parse_mode="Markdown")
    
    for i, q in enumerate(QUIZ_QUESTIONS):
        kb = InlineKeyboardBuilder()
        for opt in q.options:
            prefix = "✅ " if opt == q.correct_option else ""
            kb.button(text=f"{prefix}{opt}", callback_data="ignore")
        kb.adjust(1)
        
        await message.answer(
            f"*{i+1}.* {q.text}",
            reply_markup=kb.as_markup(),
            parse_mode="Markdown"
        )
        await asyncio.sleep(0.2) # Небольшая пауза, чтобы не словить flood limit

@dp.callback_query(F.data == "ignore")
async def handle_ignore(callback: types.CallbackQuery):
    """Пустой обработчик для декоративных кнопок."""
    await callback.answer()

@dp.message(Command("run_quiz"), F.from_user.id == config.ADMIN_ID)
async def cmd_run(message: types.Message):
    async with SessionLocal() as session:
        state = await get_game_state(session)
        if state.is_active:
            return await message.answer("Игра уже идет!")
        
        count_stmt = select(func.count(User.id))
        user_count = (await session.execute(count_stmt)).scalar()
        if user_count == 0:
            return await message.answer("Никто еще не зарегистрировался!")

        state.is_active = True
        state.current_question_index = 0
        await session.commit()
        
        # Красивое сообщение в общую группу
        await bot.send_message(
            config.GROUP_ID, 
            "🌸 *Внимание, дамы! Наша праздничная викторина начинается!*\n\n"
            "Присаживайтесь поудобнее и открывайте личные сообщения с ботом. "
            "Вас ждет увлекательное путешествие в мир красоты, истории и логики. Удачи! ✨", 
            parse_mode="Markdown"
        )

        # Индивидуальное приветствие каждой участнице в ЛС
        welcome_text = (
            "🌸 *Дорогие участницы! С праздником весны!*\n\n"
            "Мы начинаем наш праздничный квиз. Сегодня мы вспомним великих женщин, "
            "изменивших мир, погрузимся в мир искусства и немного проверим вашу интуицию.\n\n"
            "Первый вопрос появится в этом чате через несколько мгновений... Приготовьтесь! ✨🌷"
        )
        
        users = await session.execute(select(User))
        for user in users.scalars():
            try:
                await bot.send_message(user.telegram_id, welcome_text, parse_mode="Markdown")
            except Exception as e:
                logger.error(f"Failed to send welcome to {user.telegram_id}: {e}")

    await message.answer("🚀 Викторина запущена! Приветствия разосланы.")
    await asyncio.sleep(7)  # Небольшая пауза для создания интриги
    await start_current_question()

@dp.callback_query(F.data.startswith("ans_"))
async def handle_answer(callback: types.CallbackQuery):
    _, q_idx, opt_idx = callback.data.split("_", 2)
    q_idx = int(q_idx)
    opt_idx = int(opt_idx)
    
    async with SessionLocal() as session:
        state = await get_game_state(session)
        if not state.is_active or state.current_question_index != q_idx:
            return await callback.answer("Вопрос уже закрыт или игра не активна.", show_alert=True)
        
        user_stmt = select(User).where(User.telegram_id == callback.from_user.id)
        user = (await session.execute(user_stmt)).scalar_one_or_none()
        if not user: return

        # Защита от двойных кликов
        ans_stmt = select(Answer).where(Answer.user_id == user.id, Answer.question_index == q_idx)
        if (await session.execute(ans_stmt)).scalar_one_or_none():
            return await callback.answer("Вы уже ответили!", show_alert=True)
        
        # Получаем текст выбранного варианта по индексу
        chosen_option = QUIZ_QUESTIONS[q_idx].options[opt_idx]
        is_correct = QUIZ_QUESTIONS[q_idx].correct_option == chosen_option
        
        if is_correct:
            user.score += 1
        
        session.add(Answer(user_id=user.id, question_index=q_idx, is_correct=is_correct))
        await session.commit()
        
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"Ваш ответ: *{chosen_option}*\n"
            f"Ждем остальных участниц...",
            parse_mode="Markdown"
        )
        await callback.answer()

        # Проверка завершения вопроса (все ли ответили)
        total_users = (await session.execute(select(func.count(User.id)))).scalar()
        total_answers = (await session.execute(select(func.count(Answer.id)).where(Answer.question_index == q_idx))).scalar()
        
        if total_answers >= total_users:
            await finish_question()

async def set_commands(bot: Bot):
    commands = [
        types.BotCommand(command="start", description="Регистрация в викторине"),
        types.BotCommand(command="run_quiz", description="Запустить викторину (админ)"),
        types.BotCommand(command="list_questions", description="Показать все вопросы (админ)"),
    ]
    await bot.set_my_commands(commands)

async def main():
    await init_db()
    await set_commands(bot)
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
