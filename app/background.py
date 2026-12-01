"""Workers never touch Tk widgets; all interface updates run on its event loop."""
from __future__ import annotations

import queue
import threading
from pathlib import Path
from tkinter import messagebox

from .fulltext import attach_document, retrieve_fulltext, load_extraction, RetrievalCancelled


class BackgroundWork:
    def _init_background(self):
        self._callbacks = queue.Queue()
        self._fulltext_jobs = queue.Queue()
        self._fulltext_pending = set()
        self._fulltext_cancel = threading.Event()
        self._fulltext_active = False
        self._api_busy = False
        self._api_phase = ""
        self._search_message = 'Queries are retained for traceability.'
        self._export_busy = False
        self._closing_requested = False
        self._evidence_windows = {}
        self.after(100, self._drain_callbacks)

    def _post(self, callback):
        self._callbacks.put(callback)

    def _drain_callbacks(self):
        for _ in range(50):
            try:
                callback = self._callbacks.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception as error:
                self.report_callback_exception(type(error), error, error.__traceback__)
        if self._closing_requested and not (self._api_busy or self._fulltext_active or self._export_busy):
            self.destroy()
            return
        if self.project and self.project.csv_warning:
            self.work_status.set(self.project.csv_warning)
        self.after(100, self._drain_callbacks)

    def _set_search_status(self, message):
        self._search_message = message
        widget = getattr(self, "api_status_label", None)
        if widget is not None and widget.winfo_exists():
            widget.configure(text=message)
        self.work_status.set(message)

    def _safe_button(self, button, **kwargs):
        if button.winfo_exists():
            button.configure(**kwargs)

    def _queue_fulltext(self, record_id, attachment=None, source="", notes="", open_evidence=False):
        if self._closing_requested or record_id in self._fulltext_pending:
            self.work_status.set('This report is already queued.')
            return
        record = self.project.get_record(record_id)
        if not record:
            return
        if not attachment and record.get("fulltext_status") == "OBTAINED" and record.get("fulltext_path"):
            self.work_status.set('A full text is already stored.')
            return
        if not self._fulltext_active:
            self._fulltext_cancel.clear()
        self._fulltext_pending.add(record_id)
        self._fulltext_jobs.put((record_id, attachment, source, notes, open_evidence))
        self.work_status.set(f"Texts en cola: {len(self._fulltext_pending)}. Puedes seguir revisando.")
        if not self._fulltext_active:
            self._start_fulltext_job()

    def _start_fulltext_job(self):
        if self.is_demo:
            messagebox.showinfo('Demonstration project','Online retrieval is disabled in the fictional training project.',parent=self)
            return
        if self._fulltext_jobs.empty() or self._fulltext_cancel.is_set():
            while not self._fulltext_jobs.empty():
                self._fulltext_jobs.get_nowait()
            self._fulltext_pending.clear()
            self._fulltext_active = False
            return
        self._fulltext_active = True
        record_id, attachment, source, notes, open_evidence = self._fulltext_jobs.get_nowait()
        project = self.project

        def worker():
            error, result = "", None
            try:
                record = project.get_record(record_id)
                if attachment:
                    result = attach_document(project.folder, record_id, Path(attachment), source or "Archivo de la investigadora")
                else:
                    if self._fulltext_cancel.is_set():
                        raise RetrievalCancelled('Cancelled before retrieval started.')
                    result = retrieve_fulltext(record, project.folder,
                        progress=lambda msg: self._post(lambda m=msg: self.work_status.set(m)),
                        cancelled=self._fulltext_cancel.is_set,
                        on_attempt=lambda: project.begin_fulltext_attempt(record_id))
                if self._fulltext_cancel.is_set():
                    raise RetrievalCancelled('Retrieval cancelled; retry from the retrieval view.')
                latest = project.get_record(record_id)
                if latest.get("fulltext_path") != record.get("fulltext_path"):
                    raise ValueError('Document changed during retrieval; latest selection retained.')
                project.update_fulltext(record_id, result.status, result.path, result.source,
                    "\n".join(part for part in (notes or str(record.get("fulltext_notes", "")), result.message) if part))
            except Exception as caught:
                error = str(caught)
                project.log("FULLTEXT_RECOVERY_ERROR", error, record_id)
            self._post(lambda: self._finish_fulltext_job(record_id, result, error, bool(attachment), open_evidence))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_fulltext_job(self, record_id, result, error, manual, open_evidence):
        self._fulltext_pending.discard(record_id)
        self.work_status.set(error or result.message)
        if error and manual and not self._closing_requested:
            messagebox.showerror('Could not read document', error)
        elif result and result.status == "OBTAINED" and manual and not self._closing_requested:
            if open_evidence:
                self._open_evidence(self.project.get_record(record_id))
            elif self.current_page == "fulltext":
                self.navigate("fulltext")
        self._start_fulltext_job()

    def _open_evidence(self, record):
        if not record:
            return
        from .evidence import assets_folder,TRACE_NAME
        if not (assets_folder()/TRACE_NAME).is_file():
            messagebox.showinfo('Legacy extraction unavailable',
                'This legacy extraction form requires separately authorized local reference assets, which are not distributed. Full-text review and project statistics remain available.',parent=self)
            return
        record = self.project.get_record(str(record["record_id"]))
        if record.get("historical_origin"):
            self._open_fulltext(record)
            return
        path = str(record.get("fulltext_path", ""))
        if not path or not Path(path).is_file():
            messagebox.showinfo('Missing document', 'Retrieve or attach the full text before extracting data.')
            return
        if not load_extraction(path):
            self._queue_fulltext(record["record_id"], path, str(record.get("fulltext_source", "")), open_evidence=True)
            return
        existing = self._evidence_windows.get(record["record_id"])
        if existing and existing.winfo_exists():
            existing.lift()
            existing.focus()
            return
        from .evidence_ui import EvidenceWindow
        self._evidence_windows[record["record_id"]] = EvidenceWindow(self, record)

    def _cancel_texts(self):
        self._fulltext_cancel.set()
        self.work_status.set('Cancelling after the current response…')
