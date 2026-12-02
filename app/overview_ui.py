"""Project-scoped selection overview and explicit project setup."""
import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import customtkinter as ctk
from .theme import COLORS, font
from .widgets import primary_button, quiet_button
from .overview import selection_overview, export_overview
from .localisation import reason_label
from .demonstration import is_demo_project,create_demo_project

class ProjectWork:
    @property
    def is_demo(self):
        return is_demo_project(self.project)

    def _project_switch_allowed(self):
        if self._api_busy or self._fulltext_active or self._export_busy:
            messagebox.showinfo('Work in progress','Wait or cancel the job before switching projects.',parent=self)
            return False
        for window in getattr(self,'_document_windows',{}).values():
            if window.winfo_exists() and not window.can_close():return False
        return True

    def _retrieval_action(self, record, close=False):
        if not record: return
        prompt='Document the attempts and sources; this is not an exclusion.' if close else 'Describe an actual attempt (source and date), not an authorisation.'
        note=ctk.CTkInputDialog(text=prompt,title='Retrieval tracking').get_input()
        if not note or not note.strip():return
        try:
            if close:self.project.close_retrieval(record['record_id'],self.project.reviewer,note)
            else:self.project.begin_fulltext_attempt(record['record_id'],note)
            self.work_status.set('Event recorded; eligibility unchanged.')
        except Exception as e:messagebox.showerror('Not recorded',str(e),parent=self)

    def _welcome(self):
        self._clear_root()
        card = ctk.CTkFrame(self,fg_color=COLORS['surface'],corner_radius=5)
        card.grid(row=0,column=0,padx=80,pady=80,sticky='nsew')
        ctk.CTkLabel(card,text='MIRIPS v2',font=font(28,'bold')).pack(pady=(60,14))
        ctk.CTkLabel(card,text='Start a new review or open a project stored on your computer.',
                     font=font(14),wraplength=650).pack(pady=14)
        primary_button(card,'Create project',self._new_project).pack(pady=8)
        quiet_button(card,'Open existing project',self._choose_project).pack(pady=8)
        quiet_button(card,'Import backup ZIP',self._import_project).pack(pady=8)
        quiet_button(card,'Open demo project',self._open_demo_project).pack(pady=(28,6))
        ctk.CTkLabel(card,text='Optional training workspace with clearly labelled fictional data.',
                     font=font(12),text_color=COLORS['muted']).pack(pady=(0,18))

    def _open_demo_project(self):
        if not self._project_switch_allowed():return
        parent=filedialog.askdirectory(title='Choose a parent folder for a new, separate demo project',parent=self)
        if not parent:return
        try:
            project=create_demo_project(parent)
            self.open_project(project.folder)
            self.navigate('summary')
        except Exception as error:messagebox.showerror('Demo project not opened',str(error),parent=self)

    def _new_project(self):
        if not self._project_switch_allowed(): return
        name = ctk.CTkInputDialog(text='Review name:',title='Independent project').get_input()
        if not name or not name.strip(): return
        parent = filedialog.askdirectory(title='Parent folder for the new project',parent=self)
        if not parent: return
        from .project import ReviewProject, _safe_name
        try:
            project = ReviewProject.create(Path(parent)/_safe_name(name),name)
            self.open_project(project.folder)
            self.navigate('projects')
        except Exception as e: messagebox.showerror('Project not created',str(e),parent=self)

    def _choose_project(self):
        if not self._project_switch_allowed(): return
        folder = filedialog.askdirectory(title='Folder containing mirips_review.db',parent=self)
        if not folder: return
        try: self.open_project(Path(folder))
        except Exception as e: messagebox.showerror('Project not opened',str(e),parent=self)

    def _import_project(self):
        if not self._project_switch_allowed(): return
        archive = filedialog.askopenfilename(title='Review backup',filetypes=[('ZIP','*.zip')],parent=self)
        if not archive: return
        target = filedialog.asksaveasfilename(title='Choose a new review folder',parent=self)
        if not target: return
        try:
            from .project_io import restore_review
            self.open_project(restore_review(archive,target).folder)
        except Exception as e: messagebox.showerror('Backup not imported',str(e),parent=self)

    def _projects_page(self):
        body = self._page('Projects and criteria','Each folder retains its decisions, reasons and history. Data are not shared automatically.')
        body.grid_columnconfigure(0,weight=1)
        body.grid_rowconfigure(0,weight=1)
        scroll = ctk.CTkScrollableFrame(body,fg_color='transparent')
        scroll.grid(row=0,column=0,sticky='nsew');scroll.grid_columnconfigure(0,weight=1)
        actions = ctk.CTkFrame(scroll,fg_color='transparent');actions.grid(row=0,column=0,sticky='ew')
        for text,cmd in [('Create',self._new_project),('Open',self._choose_project),('Import ZIP',self._import_project)]:
            quiet_button(actions,text,cmd,width=120).pack(side='left',padx=4,pady=8)
        ctk.CTkLabel(scroll,text=self.project.name+'\n'+str(self.project.folder),font=font(13,'bold'),anchor='w',justify='left',wraplength=700).grid(row=1,column=0,sticky='ew',pady=12)
        ctk.CTkLabel(scroll,text='Reviewer',font=font(12),anchor='w').grid(row=2,column=0,sticky='ew')
        reviewer = ctk.CTkEntry(scroll,font=font(13));reviewer.grid(row=3,column=0,sticky='ew');reviewer.insert(0,self.project.reviewer)
        ctk.CTkLabel(scroll,text='Project eligibility criteria',font=font(12),anchor='w').grid(row=4,column=0,sticky='ew',pady=(12,4))
        criteria = ctk.CTkTextbox(scroll,height=145,font=font(13));criteria.grid(row=5,column=0,sticky='ew')
        criteria.insert('1.0',self.project.get_meta('eligibility_criteria',''))
        def save():
            self.project.set_meta('default_reviewer',reviewer.get().strip())
            self.project.set_eligibility_criteria(criteria.get('1.0','end'))
            self.work_status.set('Settings saved; previous decisions unchanged.')
        primary_button(scroll,'Save configuration',save).grid(row=6,column=0,sticky='w',pady=10)
        ctk.CTkLabel(scroll,text='Stage-specific catalogue. Existing identifiers cannot change meaning.',font=font(12,'bold'),anchor='w').grid(row=7,column=0,sticky='ew',pady=(12,4))
        stage=ctk.StringVar(value='screening')
        ctk.CTkOptionMenu(scroll,values=['screening','fulltext'],variable=stage,font=font(12)).grid(row=8,column=0,sticky='w')
        rid=ctk.CTkEntry(scroll,placeholder_text='New ID (e.g. POPULATION_2)',font=font(12));rid.grid(row=9,column=0,sticky='ew',pady=5)
        label=ctk.CTkEntry(scroll,placeholder_text='Literal reason definition',font=font(12));label.grid(row=10,column=0,sticky='ew',pady=5)
        catalogue=ctk.CTkTextbox(scroll,height=150,font=font(12));catalogue.grid(row=12,column=0,sticky='ew',pady=8)
        def show(_=None):
            catalogue.configure(state='normal');catalogue.delete('1.0','end')
            catalogue.insert('1.0','\n'.join(r['reason_id']+' — '+reason_label(r['reason_id'],r['label']) for r in self.project.reason_options(stage.get())))
            catalogue.configure(state='disabled')
        # CTk option menu callbacks are set explicitly so changing stage refreshes labels.
        for widget in scroll.winfo_children():
            if isinstance(widget,ctk.CTkOptionMenu): widget.configure(command=show)
        def reason(active):
            try:
                self.project.save_reason(stage.get(),rid.get().strip(),label.get().strip(),active)
                show();self.work_status.set('Catalogue updated; history retains the literal reason.')
            except Exception as e:messagebox.showerror('Catalogue unchanged',str(e),parent=self)
        buttons=ctk.CTkFrame(scroll,fg_color='transparent');buttons.grid(row=11,column=0,sticky='ew')
        quiet_button(buttons,'Add / enable',lambda:reason(True)).pack(side='left',padx=4)
        quiet_button(buttons,'Disable ID',lambda:reason(False)).pack(side='left',padx=4)
        show()

    def _overview_page(self):
        if self.is_demo:
            from .demo_charts import DemoCharts
            body=self._page('Screening Overview — demonstration','DEMONSTRATION · FICTIONAL DATA · no research results')
            body.grid_columnconfigure(0,weight=1);body.grid_rowconfigure(0,weight=1)
            self.demo_charts=DemoCharts(body,initial='Screening Overview',on_project=self._show_project_overview)
            self.demo_charts.grid(row=0,column=0,sticky='nsew')
            return
        self._project_overview_page()

    def _show_project_overview(self):
        for child in self.page_container.winfo_children():child.destroy()
        self._project_overview_page()

    def _project_overview_page(self,title='Screening Overview'):
        body = self._page(title,'Operational stage counts; not certified PRISMA or an independent study count.')
        body.grid_columnconfigure(0,weight=1);body.grid_rowconfigure(0,weight=1)
        scroll=ctk.CTkScrollableFrame(body,fg_color='transparent');scroll.grid(row=0,column=0,sticky='nsew');scroll.grid_columnconfigure(0,weight=1)
        filters=ctk.CTkFrame(scroll,fg_color='transparent');filters.grid(row=0,column=0,sticky='ew')
        if self.is_demo:
            quiet_button(scroll,'Return to fictional previews',lambda:self.navigate('overview')).grid(row=3,column=0,sticky='w',pady=8)
        initial=selection_overview(self.project)
        stage=ctk.StringVar(value='all');source=ctk.StringVar(value='All sources')
        ctk.CTkOptionMenu(filters,values=['all','screening','retrieval','fulltext'],variable=stage,font=font(11),width=140).pack(side='left',padx=4)
        ctk.CTkOptionMenu(filters,values=['All sources',*initial['sources']],variable=source,font=font(11),width=160).pack(side='left',padx=4)
        since=ctk.CTkEntry(filters,placeholder_text='From YYYY-MM-DD',width=145,font=font(11));since.pack(side='left',padx=4)
        until=ctk.CTkEntry(filters,placeholder_text='To YYYY-MM-DD',width=145,font=font(11));until.pack(side='left',padx=4)
        content=ctk.CTkFrame(scroll,fg_color='transparent');content.grid(row=2,column=0,sticky='ew');content.grid_columnconfigure(0,weight=1)
        current={}
        def refresh():
            try:
                for entry in (since,until):
                    if entry.get().strip():
                        from datetime import date
                        date.fromisoformat(entry.get().strip())
                if since.get() and until.get() and since.get()>until.get(): raise ValueError('Start date is after end date.')
                report=selection_overview(self.project,stage=stage.get(),source='' if source.get()=='All sources' else source.get(),since=since.get().strip(),until=until.get().strip())
            except Exception as e:messagebox.showerror('Filter not applied',str(e),parent=self);return
            current.clear();current.update(report)
            for child in content.winfo_children():child.destroy()
            labels={'imported_occurrences':'Imported occurrences','local_record_ids':'Local record IDs (not studies)',
                    'possible_duplicate_unresolved':'Unresolved matches','linked_previously_screened':'Linked to historical records',
                    'screened_documented':'Records screened','confirmed_duplicate_links':'Confirmed duplicate links (overlap)',
                    'screening_include':'Screening: include','screening_exclude':'Screening: exclude',
                    'screening_uncertain':'Screening: uncertain','screening_skipped':'Screening: skipped',
                    'screening_pending':'Screening: pending','selected_for_retrieval':'Selected for retrieval',
                    'retrieval_attempt_documented':'Documented retrieval attempts','not_retrieved_closed':'Reports not retrieved (closed)',
                    'not_found_without_closure':'Not found without closure','recovered_documented':'Documented retrievals',
                    'assessed_documented':'Reports assessed for eligibility','fulltext_include':'FT: include','fulltext_exclude':'FT: exclude','fulltext_uncertain':'FT: uncertain','archived':'Archived (not exclusions)'}
            text='\n'.join(labels.get(k,k)+': '+str(v) for k,v in sorted(report['metrics'].items()))
            ctk.CTkLabel(content,text=text,font=font(12),justify='left',anchor='w').grid(row=0,column=0,sticky='ew',pady=12)
            rows=report['reasons'];height=max(60,40*len(rows))
            canvas=tk.Canvas(content,height=height,bg=COLORS['surface'],highlightthickness=0)
            canvas.grid(row=1,column=0,sticky='ew')
            for i,r in enumerate(rows):
                y=10+40*i
                canvas.create_text(5,y+8,text=r['stage']+' · '+r['reason_id'],anchor='w',font=font(11),fill=COLORS['ink'])
                canvas.create_rectangle(290,y,290+2*r['percent'],y+20,fill=COLORS['teal'],outline='')
                canvas.create_text(510,y+8,text=f"{r['count']}/{r['denominator_confirmed_stage_exclusions']} ({r['percent']:.2f}%)",anchor='w',font=font(11),fill=COLORS['ink'])
            tree=ttk.Treeview(content,columns=('stage','reason','n','denom','percent'),show='headings',height=min(10,max(2,len(rows))))
            for col,title,width in [('stage','Stage',100),('reason','Reason',320),('n','n',50),('denom','Stage exclusions',145),('percent','%',65)]:
                tree.heading(col,text=title);tree.column(col,width=width,stretch=col=='reason')
            tree.grid(row=2,column=0,sticky='ew',pady=12)
            for r in rows:tree.insert('','end',values=(r['stage'],r['reason_id']+' — '+r['label'],r['count'],r['denominator_confirmed_stage_exclusions'],r['percent']))
            note='Denominator: confirmed stage exclusions. Skipped/uncertain are not exclusions. Dates describe current states; source views may overlap.'
            if report['warnings']:note+='\nWarnings ('+str(len(report['warnings']))+'): '+', '.join(sorted({r['issue'] for r in report['warnings']}))
            ctk.CTkLabel(content,text=note,wraplength=750,justify='left',font=font(11),anchor='w').grid(row=3,column=0,sticky='ew',pady=10)
        def export():
            target=filedialog.askdirectory(title='Export summary, reasons, records and history',parent=self)
            if target:
                try:
                    from datetime import datetime
                    output=Path(target)/('screening_overview_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
                    output.mkdir();export_overview(current,output);self.work_status.set('Exported: '+str(output))
                except Exception as e:messagebox.showerror('Not exported',str(e),parent=self)
        actions=ctk.CTkFrame(scroll,fg_color='transparent');actions.grid(row=1,column=0,sticky='ew',pady=10)
        quiet_button(actions,'Apply filters',refresh).pack(side='left',padx=4)
        quiet_button(actions,'Export CSV + JSON',export).pack(side='left',padx=4)
        refresh()
