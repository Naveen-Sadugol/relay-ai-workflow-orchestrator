import time
from sqlalchemy import select
from app.database import Base, engine, SessionLocal
from app.models import Run
from app.engine import execute_run
from app.config import WORKER_POLL_SECONDS

def main():
    Base.metadata.create_all(engine)
    print("Relay worker started. Press Ctrl+C to stop.")
    while True:
        db=SessionLocal()
        try:
            # queued and interrupted running runs are both resumable.
            run=db.scalars(select(Run).where(Run.status.in_(["queued","running"])).order_by(Run.created_at)).first()
            rid=run.id if run else None
        finally: db.close()
        if rid:
            execute_run(rid)
        else:
            time.sleep(WORKER_POLL_SECONDS)

if __name__ == "__main__":
    main()
