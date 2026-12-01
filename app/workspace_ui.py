"""Compact workspace; counts are descriptive and never certified PRISMA."""
import json
from tkinter import ttk
import customtkinter as ctk
from .theme import COLORS, font
from .widgets import primary_button, quiet_button
from .overview import selection_overview


class Workspace:
    def _summary_page(self):
        demo = self.is_demo
        host = self._page('MIRIPS v2 — Screening workspace', '')
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(2, weight=1)
        report = selection_overview(self.project)
        m = report['metrics']
        stats = self.project.dashboard_stats()
        context = ctk.CTkLabel(host, text='Active project: '+('Demo review' if demo else self.project.name)+
            ('  |  Demonstration · fictional data · offline' if demo else '  |  Local project'),
            font=font(12), anchor='w', wraplength=760)
        context.grid(row=0,column=0,sticky='ew',pady=(0,12))
        top = ctk.CTkFrame(host,fg_color='transparent')
        top.grid(row=1,column=0,sticky='ew',pady=(0,12));top.grid_columnconfigure(0,weight=1)
        top.grid_columnconfigure(1,weight=1)
        queue = ctk.CTkFrame(top,fg_color=COLORS['surface'],border_width=1,border_color=COLORS['border'],corner_radius=4)
        queue.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        queue.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(queue,text='Current queue',font=font(17,'bold'),anchor='w').grid(row=0,column=0,sticky='ew',padx=14,pady=(12,6))
        options = [(stats['possible'],'duplicate checks','duplicates','Review duplicates'),
                   (stats['screen_pending'],'records pending title and abstract screening','screening','Continue screening'),
                   (stats['fulltext_pending'],'reports awaiting retrieval follow-up','fulltext','Review retrieval'),
                   (stats['final_pending'],'reports awaiting eligibility assessment','final','Assess eligibility')]
        number,desc,target,label = next((x for x in options if x[0]),(0,'records awaiting a decision','sources','Import references'))
        ctk.CTkLabel(queue,text=f'{number} {desc}',font=font(14),wraplength=320,justify='left',anchor='w').grid(row=1,column=0,sticky='ew',padx=14)
        primary_button(queue,label,lambda:self.navigate(target)).grid(row=2,column=0,sticky='w',padx=14,pady=12)
        summary = ctk.CTkFrame(top,fg_color=COLORS['surface'],corner_radius=4,border_width=1,border_color=COLORS['border'])
        summary.grid(row=0,column=1,sticky='nsew');summary.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(summary,text='Project summary',font=font(17,'bold'),anchor='w').grid(row=0,column=0,sticky='ew',padx=14,pady=(12,4))
        table=ttk.Treeview(summary,columns=('metric','count'),show='headings',height=7,style='MIRIPS.Treeview')
        table.heading('metric',text='Unit / stage');table.heading('count',text='n')
        table.column('metric',width=250,stretch=True);table.column('count',width=40,stretch=False)
        table.grid(row=1,column=0,sticky='ew',padx=10,pady=(0,10))
        for title,key in [('Imported occurrences','imported_occurrences'),('Records screened','screened_documented'),
                          ('Records excluded','screening_exclude'),('Pending records','screening_pending'),
                          ('Reports assessed for eligibility','assessed_documented'),('Reports included','fulltext_include')]:
            table.insert('','end',values=(title,m[key]))
        # A possible match is never labelled as a removed duplicate.
        table.insert('','end',values=('Confirmed duplicate links',m['confirmed_duplicate_links']))
        below=ctk.CTkFrame(host,fg_color='transparent');below.grid(row=2,column=0,sticky='nsew')
        below.grid_columnconfigure(0,weight=1);below.grid_rowconfigure(1,weight=1)
        ctk.CTkLabel(below,text='Screening queue',font=font(17,'bold'),anchor='w').grid(row=0,column=0,sticky='ew',pady=(0,5))
        pending=[r for r in self.project.list_records('screening') if r.get('screening_status') in {'PENDING','SKIPPED'}]
        records=ttk.Treeview(below,columns=('title','authors','year','source','status'),show='headings',height=5,style='MIRIPS.Treeview')
        for key,title,width in [('title','Article title',310),('authors','Authors',110),('year','Year',50),('source','Source',90),('status','Status',80)]:
            records.heading(key,text=title);records.column(key,width=width,stretch=key=='title')
        for r in pending[:30]:records.insert('', 'end',iid=r['record_id'],values=(r['title'],r['authors'],r['year'],r['source_databases'],r['screening_status']))
        records.grid(row=1,column=0,sticky='nsew')
        def open_record(_=None):
            selected=records.selection()
            if selected:
                self.navigate('screening')
                table,panel=self._review_widgets('screening');table.select_record(selected[0])
        records.bind('<Double-1>',open_record);records.bind('<Return>',open_record)
        quiet_button(below,'Open selected record',open_record).grid(row=2,column=0,sticky='w',pady=6)
        ctk.CTkLabel(below,text='Recent decisions'+(' — fictional demonstration' if demo else ''),font=font(17,'bold'),anchor='w').grid(row=3,column=0,sticky='ew',pady=(7,5))
        recent=ttk.Treeview(below,columns=('date','stage','record','decision'),show='headings',height=3,style='MIRIPS.Treeview')
        for key,title,width in [('date','Recorded',140),('stage','Stage',95),('record','Record ID',190),('decision','Decision',90)]:
            recent.heading(key,text=title);recent.column(key,width=width,stretch=key=='record')
        for event in self.project.selection_history()[-8:][::-1]:
            if event['event_type'] not in {'SCREENING_DECISION','FINAL_DECISION'}:continue
            after=json.loads(event['after_json']);status=after.get('screening_status' if event['stage']=='screening' else 'final_status','')
            recent.insert('','end',values=(event['created_at'][:16].replace('T',' '),event['stage'],event['record_id'],status))
        recent.grid(row=4,column=0,sticky='ew')
        ctk.CTkLabel(below,text='Operational counts of records and reports; no independent study total is inferred.',font=font(12),anchor='w').grid(row=5,column=0,sticky='ew',pady=6)
