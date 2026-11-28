"""Small background jobs; results return to Qt's GUI thread."""

import threading

from PySide6.QtCore import QObject, Signal


class JobSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class Job:
    def __init__(self, work):
        self.work = work
        self.signals = JobSignals()

    def run(self):
        try:
            result = self.work()
        except Exception as error:
            self.signals.failed.emit(str(error))
        else:
            self.signals.finished.emit(result)


def start_job(work, finished, failed):
    job = Job(work)
    job.signals.finished.connect(finished)
    job.signals.failed.connect(failed)
    # Network requests must not hold the application open during shutdown.
    threading.Thread(target=job.run, daemon=True).start()
    return job
