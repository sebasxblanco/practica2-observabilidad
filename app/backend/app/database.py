from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import database_url

_url = database_url()
_connect_args = {"check_same_thread": False} if _url.startswith("sqlite") else {}

# hide_parameters: los valores de las consultas (p. ej. el usuario) no salen en
# los mensajes de error.
engine = create_engine(_url, connect_args=_connect_args, hide_parameters=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """Dependencia de FastAPI: abre una sesión por petición y la cierra al acabar."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
