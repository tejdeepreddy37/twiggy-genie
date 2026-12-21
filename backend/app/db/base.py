"""SQLAlchemy 2.x declarative base for Twiggy Genie models."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""
