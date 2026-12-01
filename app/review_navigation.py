"""Keep the review surface stable and resume the selected article across sessions."""
import json
import time

from .theme import COLORS


class ReviewNavigation:
    def _review_widgets(self, stage):
        view = getattr(self, "_article_review", None)
        if view and view[0] == stage and view[1].winfo_exists():
            return view[1], view[2]
        return None, None

    def _review_checkpoint(self, stage):
        try:
            saved = json.loads(self.project.get_meta("ui_review:" + stage, "{}"))
            return saved if isinstance(saved, dict) else {}
        except (ValueError, TypeError):
            return {}

    def _remember_review_position(self):
        view = getattr(self, "_article_review", None)
        if not view or not view[1].winfo_exists():
            return
        stage, table, panel = view
        selection = table.tree.selection()
        value = {"record_id": str(selection[0]) if selection else "", "query": table.search_entry.get(),
            "list_y": table.tree.yview()[0], "abstract_y": panel.abstract.yview()[0]}
        try:
            self.project.set_meta("ui_review:" + stage, json.dumps(value, ensure_ascii=False))
        except Exception:
            self.work_status.set('Decision saved; reading position could not be restored.')

    def _bind_review_position(self, stage, table, panel):
        self._article_review = (stage, table, panel)
        saved = self._review_checkpoint(stage)
        query = saved.get("query", "")
        if isinstance(query, str) and query:
            table.search_entry.insert(0, query)
        rid = saved.get("record_id", "")
        if isinstance(rid, str) and rid and table.tree.exists(rid):
            table.select_record(rid)
            def restore_scroll():
                if not table.winfo_exists() or not panel.winfo_exists():
                    return
                if table.tree.selection() != (rid,):
                    return
                for widget, key in ((table.tree, "list_y"), (panel.abstract, "abstract_y")):
                    value = saved.get(key, 0)
                    if isinstance(value, (float, int)) and 0 <= value <= 1:
                        widget.yview_moveto(value)
                table.tree.see(rid)
            # CTk geometry must settle before restoring the scroll fraction.
            table.after(80, restore_scroll)
        else:
            table.select_first()

    def _advance_review(self, stage, record_id):
        table, panel = self._review_widgets(stage)
        if table is None:
            return
        field = "screening_status" if stage == "screening" else "final_status"
        record = self.project.get_record(record_id)
        table.update_record(record, field)
        next_id = table.next_pending(record_id, field)
        if next_id:
            table.select_record(next_id)
        else:
            panel.show_record(record, field)
        self._refresh_review_counts(stage)
        labels = {"INCLUDE": 'Included', "EXCLUDE": 'Excluded', "UNCERTAIN": 'Marked uncertain', "SKIPPED": 'Skipped without an eligibility decision'}
        self.work_status.set(labels[record[field]] + ('. Saved.' if next_id else '. Nothing pending in this list.'))
        self._remember_review_position()

    def _refresh_review_counts(self, stage):
        stats = self.project.dashboard_stats()
        bar = getattr(self, "_review_stage_widgets", None)
        if not bar or not bar[0].winfo_exists():
            return
        menu, variable, label, targets = bar
        stages = (("duplicates", 'Duplicate checks', stats["possible"]),
            ("screening", 'Title and abstract', stats["screen_pending"]),
            ("fulltext", 'Full-text retrieval', stats["fulltext_pending"]),
            ("final", 'Eligibility', stats["final_pending"]))
        targets.clear()
        for key, title, count in stages:
            text = f"{title} · {count}" if count else title
            targets[text] = key
            if key == stage:
                variable.set(text)
                label.configure(text=f"{count} pending" if count else 'Nothing pending',
                    text_color=COLORS["amber"] if count else COLORS["green"])
        menu.configure(values=list(targets))

    def _commit_review_decision(self, record, status, stage, reason=None, comment=None):
        # A double-click on Exclude must not classify two different articles.
        now = time.monotonic()
        if now < getattr(self, "_decision_click_until", 0):
            return
        rid = str(record["record_id"])
        current = self.project.get_record(rid)
        if not current:
            raise ValueError('This record is no longer available.')
        reason_field = "exclusion_reason" if stage == "screening" else "final_exclusion_reason"
        comment_field = "screening_comment" if stage == "screening" else "final_comment"
        if status != "EXCLUDE":
            reason = ""
        elif reason is None:
            reason = str(current.get(reason_field, ""))
        if comment is None:
            comment = str(current.get(comment_field, ""))
        save = self.project.save_screening_decision if stage == "screening" else self.project.save_final_decision
        save(rid, status, self.project.reviewer or 'Reviewer', reason, comment)
        self._decision_click_until = time.monotonic() + .35
        self._advance_review(stage, rid)
        if stage == "screening" and status == "INCLUDE":
            self._queue_fulltext(rid)
        elif stage == "final" and status == "INCLUDE":
            self._open_evidence(self.project.get_record(rid))
