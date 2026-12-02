"""Native, responsive fictional chart gallery. No project or motor access."""
import tkinter as tk
import customtkinter as ctk
from .demo_model import VIEWS, make_scene
from .theme import COLORS, font
from .widgets import quiet_button


class DemoCharts(ctk.CTkFrame):
    def __init__(self,parent,project=None,*,initial='Screening Overview',on_project=None):
        if not getattr(parent.winfo_toplevel(),'is_demo',False):
            raise ValueError('Fictional previews require explicit demonstration mode.')
        super().__init__(parent,fg_color=COLORS['surface'],corner_radius=0)
        self.grid_columnconfigure(0,weight=1);self.grid_rowconfigure(2,weight=1)
        self.drawn_scene=None;self._fonts={};self._active=initial
        controls=ctk.CTkFrame(self,fg_color='transparent');controls.grid(row=0,column=0,sticky='ew',pady=(0,8))
        ctk.CTkLabel(controls,text='Preview',font=font(13),anchor='w').pack(side='left',padx=(0,8))
        self.selector=ctk.CTkOptionMenu(controls,values=list(VIEWS),width=295,font=font(13),
            command=self.show_view,fg_color=COLORS['accent'],button_color=COLORS['accent'],
            button_hover_color=COLORS['accent_hover'],text_color=COLORS['white'])
        self.selector.pack(side='left');self.selector.set(initial)
        if on_project is not None:
            quiet_button(controls,'Current project statistics',on_project,width=190).pack(side='right',padx=8)
        self.note=ctk.CTkLabel(self,text='Fictional examples — separate from your editable demo records.',
            font=font(12),anchor='w',text_color=COLORS['muted'])
        self.note.grid(row=1,column=0,sticky='ew',pady=(0,6))
        scroll=ctk.CTkScrollableFrame(self,fg_color=COLORS['surface'],corner_radius=0)
        scroll.grid(row=2,column=0,sticky='nsew');scroll.grid_columnconfigure(0,weight=1)
        self.canvas=tk.Canvas(scroll,bg=COLORS['surface'],highlightthickness=0,height=530)
        self.canvas.grid(row=0,column=0,sticky='ew')
        self.canvas.bind('<Configure>',self._render_scene)
        self.show_view(initial)

    def show_view(self,view):
        if view not in VIEWS:raise ValueError('Unknown demo view')
        self._active=view;self.selector.set(view)
        self.canvas.configure(height=760 if view=='Workflow summary' else 530)
        self._render_scene()

    def _render_scene(self,event=None):
        width=self.canvas.winfo_width()
        if width<100:return
        self.canvas.delete('all');scene=make_scene(self._active,width)
        self.drawn_scene=scene
        for item in scene.items:
            if item['kind']=='rect':
                self.canvas.create_rectangle(item['x'],item['y'],item['x']+item['w'],item['y']+item['h'],
                    fill=item['fill'],outline=item['stroke'] or '',width=1)
            elif item['kind']=='line':
                self.canvas.create_line(item['x1'],item['y1'],item['x2'],item['y2'],fill=item['colour'],
                    width=1,arrow=tk.LAST if item['arrow'] else tk.NONE)
            else:
                key=(item['size'],item['weight'])
                if key not in self._fonts:self._fonts[key]=font(*key)
                self.canvas.create_text(item['x'],item['y'],text=item['text'],font=self._fonts[key],
                    fill=item['colour'],anchor={'start':'nw','middle':'n','end':'ne'}[item['anchor']])
