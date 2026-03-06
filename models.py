from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    score: Mapped[int] = mapped_column(default=0)
    
    answers: Mapped[list["Answer"]] = relationship(back_populates="user")

class GameState(Base):
    __tablename__ = "game_state"
    
    id: Mapped[int] = mapped_column(primary_key=True)
    current_question_index: Mapped[int] = mapped_column(default=-1)
    is_active: Mapped[bool] = mapped_column(default=False)

class Answer(Base):
    __tablename__ = "answers"
    
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    question_index: Mapped[int] = mapped_column(Integer)
    is_correct: Mapped[bool] = mapped_column(Boolean)
    
    user: Mapped["User"] = relationship(back_populates="answers")
    
    __table_args__ = (UniqueConstraint("user_id", "question_index", name="uq_user_question"),)
