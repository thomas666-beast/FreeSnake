"""
"My titles" tab: create movies and series, add episodes, publish.

A movie: one video. A series: videos in seasons. Publish uploads what is not in Freenet yet and gives
a link (SSK@...) that you send to your friends. Publishing again after a change (a new episode, a better
description) gives the next revision of the same link; videos that are already uploaded are not uploaded again.
"""

import os
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from Fmovie.Base.DataBase import MOVIE_KEY, MediaModel, WorkModel
from Fmovie.Base.Index import episode_label
from Fmovie.Base.Naming import natural_key

from . import Pickers
from .Common import human_date, human_size
from .Dialogs import VIDEO_TYPES, EpisodeDialog, FormDialog, LinkDialog, TitleDialog


def work_status(work):
    if work['version'] < 0:
        return 'not published'
    return 'changes to publish' if work['dirty'] else 'published ({0})'.format(work['version'])


class PublishTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.works = {}                 # iid -> dict of the work table
        self.rows = []                  # media rows of the selected work
        self._build()
        app.add_listener(self.update_buttons)

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        left = ttk.Frame(self, padding=(0, 0, 8, 0))
        left.pack(side='left', fill='y')
        ttk.Label(left, text='My movies and series', font=('TkDefaultFont', 10, 'bold')).pack(anchor='w')
        table = ttk.Frame(left)
        table.pack(fill='both', expand=True, pady=4)
        self.tree = ttk.Treeview(table, columns=('title', 'kind', 'status'), show='headings',
                                 selectmode='browse', height=16)
        for key, text, width in (('title', 'Title', 170), ('kind', 'Type', 55), ('status', 'Status', 120)):
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, anchor='w')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self._show_work())
        self.tree.bind('<Double-1>', lambda _event: self.watch())

        row = ttk.Frame(left)
        row.pack(fill='x')
        self.btn_movie = ttk.Button(row, text='New movie...', command=self.new_movie)
        self.btn_series = ttk.Button(row, text='New series...', command=self.new_series)
        self.btn_delete = ttk.Button(row, text='Delete', command=self.delete_work)
        for button in (self.btn_movie, self.btn_series, self.btn_delete):
            button.pack(side='left', padx=(0, 4), pady=2)

        right = ttk.Frame(self)
        right.pack(side='left', fill='both', expand=True)
        self.lbl_title = ttk.Label(right, text='Create a movie or a series, or choose one',
                                   font=('TkDefaultFont', 12, 'bold'), wraplength=620)
        self.lbl_title.pack(anchor='w')
        self.lbl_meta = ttk.Label(right, text='', foreground='#555')
        self.lbl_meta.pack(anchor='w')

        description = ttk.Frame(right)
        description.pack(fill='x', pady=(6, 0))
        self.description = tk.Text(description, height=5, wrap='word', state='disabled', font=('TkDefaultFont', 10))
        desc_scroll = ttk.Scrollbar(description, orient='vertical', command=self.description.yview)
        self.description.configure(yscrollcommand=desc_scroll.set)
        self.description.pack(side='left', fill='x', expand=True)
        desc_scroll.pack(side='right', fill='y')

        link = ttk.Frame(right)
        link.pack(fill='x', pady=(8, 0))
        ttk.Label(link, text='Link').pack(side='left')
        self.link_var = tk.StringVar()
        ttk.Entry(link, textvariable=self.link_var, state='readonly').pack(side='left', fill='x', expand=True, padx=6)
        self.btn_copy = ttk.Button(link, text='Copy', command=self.copy_link)
        self.btn_copy.pack(side='left')

        self.episodes_frame = ttk.LabelFrame(right, text='Videos', padding=6)
        self.episodes_frame.pack(fill='both', expand=True, pady=(8, 0))
        episode_table = ttk.Frame(self.episodes_frame)
        episode_table.pack(fill='both', expand=True)
        self.episode_tree = ttk.Treeview(episode_table, columns=('title', 'size', 'state'),
                                         selectmode='browse', height=10)
        self.episode_tree.heading('#0', text='Season / episode')
        self.episode_tree.column('#0', width=150, anchor='w')
        for key, text, width in (('title', 'Title', 300), ('size', 'Size', 80), ('state', 'State', 110)):
            self.episode_tree.heading(key, text=text)
            self.episode_tree.column(key, width=width, anchor='w')
        episode_scroll = ttk.Scrollbar(episode_table, orient='vertical', command=self.episode_tree.yview)
        self.episode_tree.configure(yscrollcommand=episode_scroll.set)
        self.episode_tree.pack(side='left', fill='both', expand=True)
        episode_scroll.pack(side='right', fill='y')
        self.episode_tree.bind('<<TreeviewSelect>>', lambda _event: self.update_buttons())
        self.episode_tree.bind('<Double-1>', lambda _event: self.edit_episode())

        row = ttk.Frame(self.episodes_frame)
        row.pack(fill='x', pady=(6, 0))
        self.btn_add = ttk.Button(row, text='Add episodes...', command=self.add_episodes)
        self.btn_folder = ttk.Button(row, text='Add a folder...', command=self.add_folder)
        self.btn_edit = ttk.Button(row, text='Edit...', command=self.edit_episode)
        self.btn_remove = ttk.Button(row, text='Remove', command=self.remove_episode)
        self.btn_change = ttk.Button(row, text='Change the video...', command=self.change_video)
        for button in (self.btn_add, self.btn_folder, self.btn_edit, self.btn_remove, self.btn_change):
            button.pack(side='left', padx=(0, 4))

        actions = ttk.Frame(right)
        actions.pack(fill='x', pady=(8, 0))
        self.btn_publish = ttk.Button(actions, text='Publish', command=self.publish)
        self.btn_publish.pack(side='right')
        self.btn_watch = ttk.Button(actions, text='Watch', command=self.watch)
        self.btn_watch.pack(side='right', padx=6)
        self.btn_info = ttk.Button(actions, text='Title and description...', command=self.edit_work)
        self.btn_info.pack(side='right')
        self.update_buttons()

    # ---- list -------------------------------------------------------------
    def reload(self):
        db = self.app.db
        works = WorkModel(db).select_all() if db else []
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.works = {str(work['id']): dict(work) for work in works}
        for work in works:
            self.tree.insert('', 'end', iid=str(work['id']),
                             values=(work['title'], 'Movie' if work['kind'] == 'movie' else 'Series',
                                     work_status(work)))
        for iid in keep:
            if iid in self.works:
                self.tree.selection_set(iid)
        self._show_work()

    def selected_work(self):
        selection = self.tree.selection()
        return self.works.get(selection[0]) if selection else None

    def _selected_episode(self):
        """(season, number) of the selected episode row, (season, None) of a season row, or None."""
        selection = self.episode_tree.selection()
        if not selection:
            return None
        kind, _, rest = selection[0].partition(':')
        if kind == 'e':
            season, number = rest.split('-')
            return int(season), int(number)
        return (int(rest), None) if kind == 's' else None

    # ---- details ----------------------------------------------------------
    def _show_work(self):
        work = self.selected_work()
        self.episode_tree.delete(*self.episode_tree.get_children())
        self.rows = []
        if not work:
            self.lbl_title.config(text='Create a movie or a series, or choose one')
            self.lbl_meta.config(text='')
            self._set_description('')
            self.link_var.set('')
            self.update_buttons()
            return

        self.rows = [dict(row) for row in MediaModel(self.app.db).select_work(work['id'])]
        self.lbl_title.config(text=work['title'])
        seasons = sorted({row['season'] for row in self.rows})
        what = 'Movie' if work['kind'] == 'movie' else 'Series: {0} season{1}, {2} episode{3}'.format(
            len(seasons), '' if len(seasons) == 1 else 's', len(self.rows), '' if len(self.rows) == 1 else 's')
        total = human_size(sum(row['size'] for row in self.rows))
        self.lbl_meta.config(text='  |  '.join(part for part in (
            what, work['year'], total, work_status(work),
            'published {0}'.format(human_date(work['published_at'])) if work['published_at'] else '') if part))
        self._set_description(work['description'] or '(no description)')
        self.link_var.set('{0}-{1}'.format(work['pub'], work['version']) if work['version'] >= 0 else '')

        self.episodes_frame.config(text='Video' if work['kind'] == 'movie' else 'Episodes')
        for season in seasons:
            node = 's:{0}'.format(season)
            if work['kind'] == 'series':
                self.episode_tree.insert('', 'end', iid=node, text='Season {0}'.format(season), open=True)
        for row in self.rows:
            state = 'uploaded' if row['chk'] else ('to upload' if Path(row['path']).is_file() else 'FILE MISSING')
            if work['kind'] == 'movie':
                self.episode_tree.insert('', 'end', iid='e:0-0', text=Path(row['path']).name,
                                         values=('', human_size(row['size']), state))
            else:
                self.episode_tree.insert('s:{0}'.format(row['season']), 'end',
                                         iid='e:{0}-{1}'.format(row['season'], row['number']),
                                         text=episode_label(row['season'], row['number']),
                                         values=(row['title'], human_size(row['size']), state))
        self.update_buttons()

    def _set_description(self, text):
        self.description.config(state='normal')
        self.description.delete('1.0', 'end')
        self.description.insert('1.0', text)
        self.description.config(state='disabled')

    def update_buttons(self):
        app = self.app
        ready = app.cinema is not None and not app.busy
        work = self.selected_work() if hasattr(self, 'works') else None
        series = bool(work) and work['kind'] == 'series'
        movie = bool(work) and work['kind'] == 'movie'
        episode = self._selected_episode() if work else None
        has_episode = bool(episode) and episode[1] is not None

        def state(enabled):
            return 'normal' if enabled else 'disabled'

        self.btn_movie.config(state=state(ready and app.connected))
        self.btn_series.config(state=state(ready and app.connected))
        self.btn_delete.config(state=state(ready and bool(work)))
        self.btn_add.config(state=state(ready and series))
        self.btn_folder.config(state=state(ready and series))
        self.btn_edit.config(state=state(ready and series and has_episode))
        self.btn_remove.config(state=state(ready and series and has_episode))
        self.btn_change.config(state=state(ready and movie))
        self.btn_info.config(state=state(ready and bool(work)))
        self.btn_watch.config(state=state(bool(work) and bool(self.rows)))
        self.btn_copy.config(state=state(bool(self.link_var.get())))
        can_publish = (ready and app.connected and bool(work) and bool(self.rows)
                       and (work['dirty'] or work['version'] < 0))
        self.btn_publish.config(state=state(can_publish))

    # ---- create, edit -----------------------------------------------------
    def _need_connection(self):
        if not self.app.connected:
            messagebox.showinfo('Connect first', 'Press Connect: a new title needs keys from your node.',
                                parent=self.app.root)
            return False
        return True

    def new_movie(self):
        if not self._need_connection():
            return
        dialog = TitleDialog(self.app.root, 'New movie', with_video=True, ok_text='Create')
        if not dialog.result:
            return
        values, cinema = dialog.result, self.app.cinema
        self.app.submit(lambda: cinema.create_movie(values['title'], values['video'], values['description'],
                                                    values['year']),
                        self._created, status='creating the movie')

    def new_series(self):
        if not self._need_connection():
            return
        dialog = TitleDialog(self.app.root, 'New series', ok_text='Create')
        if not dialog.result:
            return
        values, cinema = dialog.result, self.app.cinema
        self.app.submit(lambda: cinema.create_series(values['title'], values['description'], values['year']),
                        self._created, status='creating the series')

    def _created(self, name):
        self.reload()
        for iid, work in self.works.items():
            if work['name'] == name:
                self.tree.selection_set(iid)
        self._show_work()

    def edit_work(self):
        work = self.selected_work()
        if not work:
            return
        dialog = TitleDialog(self.app.root, 'Title and description',
                             {'title': work['title'], 'year': work['year'], 'description': work['description']},
                             ok_text='Save')
        if not dialog.result:
            return
        values, cinema, name = dialog.result, self.app.cinema, work['name']
        self.app.submit(lambda: cinema.update_work(name, values['title'], values['description'], values['year']),
                        lambda _r: self.reload(), status='saving')

    def delete_work(self):
        work = self.selected_work()
        if not work or not messagebox.askyesno(
                'Delete', 'Delete "{0}" from this program?\n\nWhat is already in Freenet stays there. '
                          'The keys of the title are deleted: you can not publish new revisions any more.'.format(
                              work['title']), icon='warning', parent=self.app.root):
            return
        cinema, name = self.app.cinema, work['name']
        self.app.submit(lambda: cinema.delete_work(name), lambda _r: self.reload(), status='deleting')

    # ---- videos -----------------------------------------------------------
    def _default_season(self):
        selected = self._selected_episode()
        if selected:
            return selected[0]
        return max((row['season'] for row in self.rows), default=1)

    def add_episodes(self):
        work = self.selected_work()
        if not work:
            return
        paths = Pickers.open_files(self.app.root, 'Choose the videos', VIDEO_TYPES)
        if not paths:
            return
        dialog = FormDialog(self.app.root, 'Season', [('season', 'Season', True)],
                            {'season': str(self._default_season())}, ok_text='Add',
                            intro='Videos whose file name says the season (S02E05) keep it. For the others this '
                                  'season is used; the episode numbers come from the file names, or follow the '
                                  'last episode.', width=8)
        if not dialog.result:
            return
        try:
            season = int(dialog.result['season'])
        except ValueError:
            messagebox.showwarning('Invalid value', 'The season must be a number.', parent=self.app.root)
            return
        cinema, name = self.app.cinema, work['name']
        self.app.submit(lambda: cinema.add_episodes(name, sorted(paths, key=natural_key), season),
                        self._added, status='adding episodes')

    def add_folder(self):
        work = self.selected_work()
        if not work:
            return
        folder = Pickers.open_folder(self.app.root, 'Choose the folder of the season', os.path.expanduser('~'))
        if not folder:
            return
        cinema, name, season = self.app.cinema, work['name'], self._default_season()
        self.app.submit(lambda: cinema.add_folder(name, folder, None if self._season_in(folder) else season),
                        self._added, status='adding the folder')

    @staticmethod
    def _season_in(folder):
        from Fmovie.Base.Cinema import SEASON_IN_FOLDER
        return bool(SEASON_IN_FOLDER.search(Path(folder).name))

    def _added(self, added):
        self.app.log('added {0} video{1}: {2}'.format(len(added), '' if len(added) == 1 else 's',
                                                      ', '.join(label for label, _name in added) or '-'))
        self.reload()

    def edit_episode(self):
        work, selected = self.selected_work(), self._selected_episode()
        if not work or work['kind'] != 'series' or not selected or selected[1] is None:
            return
        row = next((r for r in self.rows if (r['season'], r['number']) == selected), None)
        if not row:
            return
        dialog = EpisodeDialog(self.app.root, {'season': row['season'], 'number': row['number'],
                                               'title': row['title'], 'description': row['description']})
        if not dialog.result:
            return
        values, cinema, name = dialog.result, self.app.cinema, work['name']
        self.app.submit(lambda: cinema.edit_episode(name, selected[0], selected[1], values['season'],
                                                    values['number'], values['title'], values['description']),
                        lambda _r: self.reload(), status='saving the episode')

    def remove_episode(self):
        work, selected = self.selected_work(), self._selected_episode()
        if not work or not selected or selected[1] is None:
            return
        if not messagebox.askyesno('Remove', 'Remove {0} from the list?\n(Your file is not deleted.)'.format(
                episode_label(*selected)), parent=self.app.root):
            return
        cinema, name = self.app.cinema, work['name']
        self.app.submit(lambda: cinema.remove_episode(name, selected[0], selected[1]),
                        lambda _r: self.reload(), status='removing')

    def change_video(self):
        work = self.selected_work()
        if not work or work['kind'] != 'movie':
            return
        path = Pickers.open_file(self.app.root, 'Choose the new video', VIDEO_TYPES)
        if not path:
            return
        cinema, name = self.app.cinema, work['name']
        self.app.submit(lambda: cinema.replace_video(name, path, *MOVIE_KEY), lambda _r: self.reload(),
                        status='changing the video')

    # ---- publish, share, watch --------------------------------------------
    def publish(self):
        work = self.selected_work()
        if not work or not self._need_connection():
            return
        todo = [row for row in self.rows if not row['chk']]
        text = 'Upload {0} video{1} ({2}) and publish "{3}"?'.format(
            len(todo), '' if len(todo) == 1 else 's', human_size(sum(r['size'] for r in todo)), work['title']) \
            if todo else 'Publish the changes of "{0}"? No video has to be uploaded again.'.format(work['title'])
        if not messagebox.askyesno('Publish', text + '\n\nIt can take a long time. You can quit: the uploads '
                                   'that are finished are kept.', parent=self.app.root):
            return
        cinema, name = self.app.cinema, work['name']
        queue = self.app.ui_queue
        self.app.submit(lambda: cinema.publish(name, lambda label, percent: queue.put(
            ('call', self.app.set_progress, (label, percent)))), lambda link: self._published(work, link),
            on_error=self._publish_failed, status='publishing')

    def _published(self, work, link):
        self.app.set_progress('', None)
        self.reload()
        LinkDialog(self.app.root, 'Published',
                   '"{0}" is published. Send this link to your friends: they paste it in "Add by link" of '
                   'their Library. The link is already in your clipboard.'.format(work['title']), link)

    def _publish_failed(self, error):
        self.app.set_progress('', None)
        self.reload()
        self.app.show_error(error)

    def copy_link(self):
        link = self.link_var.get()
        if link:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(link)
            self.app.log('link copied: ' + link)

    def watch(self):
        work = self.selected_work()
        if work and self.rows:
            self.app.watch_work(work['name'])
