"""SQLite 데이터베이스 엔진 초기화 및 연결 PRAGMA 설정 모듈"""

from sqlite3 import Connection

from alembic.config import Config
from sqlalchemy import create_engine, event

from app.core.paths import BACKEND_DIR


SQLITE_BUSY_TIMEOUT_MS = 5000

# Alembic과 애플리케이션이 동일한 SQLite 파일 경로 사용
config_path = BACKEND_DIR / "alembic.ini"
database_url = Config(config_path).get_main_option("sqlalchemy.url")

if not database_url:
    raise RuntimeError("alembic.ini에 sqlalchemy.url이 설정되어 있지 않습니다.")

engine = create_engine(database_url, connect_args={"autocommit": False})


@event.listens_for(engine, "connect")
def enable_foreign_keys(dbapi_connection: Connection, _connection_record: object) -> None:
    """새 SQLite 연결 생성 시 동시성 보호 PRAGMA와 외래 키 검사 활성화

    Args:
        dbapi_connection: SQLAlchemy가 새로 생성한 SQLite DBAPI 연결 객체
        _connection_record: SQLAlchemy 연결 풀 레코드(미사용)
    """
    previous_autocommit = dbapi_connection.autocommit

    # WAL·synchronous·외래 키 PRAGMA는 트랜잭션 외부에서만 안전하게 적용
    dbapi_connection.autocommit = True
    try:
        dbapi_connection.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}").close()
        dbapi_connection.execute("PRAGMA journal_mode=WAL").close()
        dbapi_connection.execute("PRAGMA synchronous=NORMAL").close()
        dbapi_connection.execute("PRAGMA foreign_keys=ON").close()
    finally:
        dbapi_connection.autocommit = previous_autocommit
