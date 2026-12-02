"""General full-text reading with no topic-specific extraction or assessment."""
from __future__ import annotations
import os,subprocess,sys
import tkinter as tk
from tkinter import ttk
from pathlib import Path
import customtkinter as ctk
from .fulltext import load_extraction
from .theme import COLORS,font
from .widgets import quiet_button

def open_local_path(path):
    path=Path(path).resolve()
    if not path.exists():raise FileNotFoundError('Local path is unavailable.')
    if sys.platform=='win32':os.startfile(path)
    else:subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(path)])

class DocumentWindow(ctk.CTkToplevel):
    def __init__(self,app,record):
        super().__init__(app)
        self.title('Full-text reader · MIRIPS v2')
        self.geometry('1060x760');self.minsize(820,540);self.transient(app)
        self.grid_columnconfigure(0,weight=1);self.grid_rowconfigure(2,weight=1)
        ctk.CTkLabel(self,text=record.get('title','Full-text report'),font=font(20,'bold'),
            justify='left',anchor='w',wraplength=740).grid(row=0,column=0,sticky='ew',padx=22,pady=(18,8))
        document=load_extraction(record.get('fulltext_path','')) or {}
        warnings=' · '.join(str(value).replace('NECESITA_OCR:','OCR required:') for value in document.get('warnings',[]))
        if not document.get('identity_verified'):
            warnings=(warnings+' · ' if warnings else '')+'Attachment identity was not automatically verified; confirm the source.'
        ctk.CTkLabel(self,text=warnings or 'Read the report against your project criteria; decisions and notes stay in the screening view.',
            font=font(12),text_color=COLORS['muted'],anchor='w',justify='left',wraplength=740).grid(row=1,column=0,sticky='ew',padx=22,pady=(0,10))
        reading=ctk.CTkFrame(self,fg_color=COLORS['surface'],corner_radius=0)
        reading.grid(row=2,column=0,sticky='nsew',padx=22,pady=6)
        reading.grid_columnconfigure(0,weight=1);reading.grid_rowconfigure(0,weight=1)
        self.source=tk.Text(reading,font=font(14),wrap='word',bg=COLORS['surface'],fg=COLORS['ink'],
            relief='flat',highlightthickness=0,padx=12,pady=12,width=70,height=18)
        self.source.grid(row=0,column=0,sticky='nsew')
        scrollbar=ttk.Scrollbar(reading,orient='vertical',command=self.source.yview,style='MIRIPS.Vertical.TScrollbar')
        scrollbar.grid(row=0,column=1,sticky='ns');self.source.configure(yscrollcommand=scrollbar.set)
        text='\n\n'.join('['+str(block.get('location',''))+']\n'+str(block.get('text','')) for block in document.get('blocks',[]))
        self.source.insert('1.0',text or 'No extractable text. Open the original document or attach a searchable copy.')
        self.source.configure(state='disabled')
        actions=ctk.CTkFrame(self,fg_color='transparent');actions.grid(row=3,column=0,sticky='ew',padx=22,pady=14)
        quiet_button(actions,'Open original document',lambda:open_local_path(record['fulltext_path']),width=210).pack(side='left')
        quiet_button(actions,'Close',self.destroy,width=100).pack(side='right')

    def can_close(self):return True
