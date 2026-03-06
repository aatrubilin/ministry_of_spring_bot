import os
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from models import Base, GameState
from config import config

# Создаем папку data, если её нет (для sqlite)
if not os.path.exists("./data"):
    os.makedirs("./data")

engine = create_async_engine(config.DATABASE_URL)
SessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False)

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    async with SessionLocal() as session:
        # Инициализируем состояние игры, если его нет
        state = await session.get(GameState, 1)
        if not state:
            session.add(GameState(id=1, current_question_index=-1, is_active=False))
            await session.commit()
