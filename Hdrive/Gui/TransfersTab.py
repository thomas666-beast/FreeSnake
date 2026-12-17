"""
"Transfers" tab: uploads, downloads, checks and backups, what is waiting and what is running.
"""

from tkinter import ttk

STATUS_TEXT = {'queued': 'waiting', 'running': 'running', 'done': 'done', 'failed': 'FAILED', 'cancelled': 'stopped'}


class TransfersTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self._build()
        app.add_listener(self.update_buttons)

    def _build(self):
        bar = ttk.Frame(self)
        bar.pack(fill='x', pady=(0, 4))
        self.btn_cancel = ttk.Button(bar, text='Stop selected', command=self._cancel)
        self.btn_cancel.pack(side='left', padx=2)
        self.btn_clear = ttk.Button(bar, text='Clear finished', command=self._clear)
        self.btn_clear.pack(side='left', padx=2)
        self.lbl_summary = ttk.Label(bar, text='', foreground='#777')
        self.lbl_summary.pack(side='right')

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=('kind', 'name', 'status', 'progress', 'detail'), show='headings',
                                 selectmode='extended', height=14)
        for key, title, width, stretch in (('kind', 'What', 90, False), ('name', 'File', 280, True), ('status', 'Status', 90, False),
                                           ('progress', 'Progress', 80, False), ('detail', 'Details', 300, True)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, stretch=stretch, anchor='center' if key == 'progress' else 'w')
        for tag, colour in (('running', '#1a5fb4'), ('failed', '#b3261e'), ('done', '#1a7f37'), ('cancelled', '#777777')):
            self.tree.tag_configure(tag, foreground=colour)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self.update_buttons())
        self.update_buttons()

    def reload(self):
        jobs = self.app.jobs
        selected = self.tree.selection()
        known = set(self.tree.get_children())
        wanted = [str(job_id) for job_id in jobs]
        for iid in known - set(wanted):
            self.tree.delete(iid)
        for position, job_id in enumerate(jobs):
            job = jobs[job_id]
            values = (job['kind'], job['name'], STATUS_TEXT.get(job['status'], job['status']),
                      '{0:.0f}%'.format(job['percent']) if job['status'] in ('running', 'done') else '', job['text'])
            iid = str(job_id)
            if iid in known:
                self.tree.item(iid, values=values, tags=(job['status'],))
            else:
                self.tree.insert('', position, iid=iid, values=values, tags=(job['status'],))
        keep = [iid for iid in selected if iid in jobs or iid.isdigit() and int(iid) in jobs]
        if keep:
            self.tree.selection_set(keep)
        running = sum(1 for job in jobs.values() if job['status'] == 'running')
        waiting = sum(1 for job in jobs.values() if job['status'] == 'queued')
        self.lbl_summary.config(text='{0} running, {1} waiting'.format(running, waiting) if running or waiting else 'nothing to do')
        self.update_buttons()

    def update_buttons(self):
        jobs = self.app.jobs
        selected = [jobs[int(iid)] for iid in self.tree.selection() if iid.isdigit() and int(iid) in jobs]
        self.btn_cancel.config(state='normal' if any(job['status'] in ('queued', 'running') for job in selected) else 'disabled')
        self.btn_clear.config(state='normal' if any(job['status'] in ('done', 'failed', 'cancelled') for job in jobs.values()) else 'disabled')

    def _cancel(self):
        for iid in self.tree.selection():
            if iid.isdigit():
                self.app.cancel_job(int(iid))

    def _clear(self):
        self.app.clear_jobs()
