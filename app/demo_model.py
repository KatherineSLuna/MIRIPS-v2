"""Fixed fictional presentation fixtures. No project access or scoring imports."""
from __future__ import annotations
from dataclasses import dataclass, field
import html
import textwrap

VIEWS = ('Screening Overview','Results','Exclusion reasons summary','Records by source',
         'Screening progress by stage','Workflow summary')
PALETTE = {'navy':'#1D324D','slate':'#5F738C','bark':'#7C4935','cloud':'#DFE4E4',
           'ivory':'#F1EADC','white':'#FFFFFF','offwhite':'#F7F8F6','muted':'#52616C',
           'track':'#E8EDF3'}
COUNTS = dict(identified=180,duplicates=30,screened=150,screen_excluded=110,
              selected=40,not_sought=4,sought=36,not_retrieved=6,retrieved=30,
              not_assessed=3,assessed=27,ft_excluded=7,included=20)
SOURCES = (('PubMed',64),('Europe PMC',46),('Scopus',36),('Embase',22),('Web of Science',12))
SCREEN_REASONS = (('Population',45),('Outcome',30),('Study design',20),('Document type',15))
FT_REASONS = (('Population',3),('Diagnostic contrast',2),('Matrix',2))
RESULTS = (('Candidate A',68,62),('Candidate B',52,49),('Candidate C',37,35),('Candidate D',26,24))

def validate_fixture():
    c=COUNTS
    return {
        'identification':c['identified']-c['duplicates']==c['screened'],
        'screening':c['screened']==c['screen_excluded']+c['selected'],
        'selection_vs_attempt':c['selected']==c['sought']+c['not_sought'],
        'retrieval':c['sought']==c['retrieved']+c['not_retrieved'],
        'assessment':c['retrieved']==c['assessed']+c['not_assessed'],
        'disposition':c['assessed']==c['included']+c['ft_excluded'],
        'sources_are_occurrences':sum(n for _,n in SOURCES)==c['identified'],
        'screen_reasons':sum(n for _,n in SCREEN_REASONS)==c['screen_excluded'],
        'ft_reasons':sum(n for _,n in FT_REASONS)==c['ft_excluded'],
    }

@dataclass
class Scene:
    width: int
    height: int
    view: str
    items: list = field(default_factory=list)
    def rect(self,x,y,w,h,fill,stroke=None):
        self.items.append(dict(kind='rect',x=x,y=y,w=w,h=h,fill=fill,stroke=stroke))
    def line(self,x1,y1,x2,y2,colour=None,arrow=False):
        self.items.append(dict(kind='line',x1=x1,y1=y1,x2=x2,y2=y2,colour=colour or PALETTE['cloud'],arrow=arrow))
    def text(self,x,y,value,size=13,weight='normal',colour=None,anchor='start',width=None):
        lines=[]
        for part in str(value).split('\n'):
            lines.extend(textwrap.wrap(part,max(10,int(width/(size*.55)))) if width else [part])
        for i,line in enumerate(lines):
            self.items.append(dict(kind='text',x=x,y=y+i*size*1.35,text=line,size=size,
                                   weight=weight,colour=colour or PALETTE['navy'],anchor=anchor))
    def svg(self):
        p=['<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" viewBox="0 0 %s %s" role="img">'%(self.width,self.height,self.width,self.height),
           '<title>'+html.escape(self.view)+' — DEMONSTRATION · FICTIONAL DATA</title>',
           '<desc>Fixed fictional values for visual review, not research results or certified PRISMA.</desc>',
           '<defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0,0 L7,3.5 L0,7" fill="#52616C"/></marker></defs>',
           '<rect width="100%" height="100%" fill="#FFFFFF"/>']
        for a in self.items:
            if a['kind']=='rect':
                p.append(f'<rect x="{a["x"]}" y="{a["y"]}" width="{a["w"]}" height="{a["h"]}" fill="{a["fill"]}" stroke="{a["stroke"] or "none"}"/>')
            elif a['kind']=='line':
                end=' marker-end="url(#arrow)"' if a['arrow'] else ''
                p.append(f'<line x1="{a["x1"]}" y1="{a["y1"]}" x2="{a["x2"]}" y2="{a["y2"]}" stroke="{a["colour"]}"{end}/>')
            else:
                p.append(f'<text x="{a["x"]}" y="{a["y"]}" font-family="IBM Plex Sans, sans-serif" font-size="{a["size"]}" font-weight="{600 if a["weight"]=="bold" else 400}" fill="{a["colour"]}" text-anchor="{a["anchor"]}" dominant-baseline="hanging">{html.escape(a["text"])}</text>')
        return '\n'.join(p+['</svg>'])

def heading(s,title,subtitle):
    s.text(20,14,'DEMONSTRATION  ·  FICTIONAL DATA',12,'bold',PALETTE['slate'])
    s.text(20,38,title,18,'bold')
    s.text(20,65,subtitle,12,colour=PALETTE['muted'],width=s.width-40)

def axis(s,left,right,y,maximum,ticks,label,percent=False):
    for tick in ticks:
        x=left+(right-left)*tick/maximum
        s.line(x,y,x,y+4,PALETTE['muted'])
        s.text(x,y+8,str(tick)+('%' if percent else ''),12,colour=PALETTE['muted'],anchor='middle')
    s.line(left,y,right,y,PALETTE['muted'])
    s.text((left+right)/2,y+32,label,13,anchor='middle')

def make_scene(view,width=920):
    if view not in VIEWS:raise ValueError('Unknown demo view')
    w=max(680,int(width));p=PALETTE;c=COUNTS
    s=Scene(w,760 if view=='Workflow summary' else 530,view)
    if view=='Screening Overview':
        heading(s,view,'Fictional examples, kept separate from your editable demo project.')
        gap=12;cw=(w-40-3*gap)/4
        for i,(label,n) in enumerate((('Imported occurrences',180),('Records screened',150),('Reports retrieved',30),('Reports included',20))):
            x=20+i*(cw+gap);s.rect(x,110,cw,83,p['offwhite'],p['cloud'])
            s.text(x+12,122,label,12,width=cw-20);s.text(x+12,153,n,22,'bold')
        s.text(20,218,'Stage accounting',16,'bold')
        rows=(('Records excluded at screening',110),('Selected for retrieval',40),('Attempts documented',36),
              ('Reports not retrieved',6),('Reports assessed for eligibility',27),('Reports excluded after assessment',7))
        for i,(label,n) in enumerate(rows):
            y=251+i*32;s.line(20,y+25,w-20,y+25);s.text(26,y,label);s.text(w-30,y,n,13,'bold',anchor='end')
        s.text(20,470,'Counts describe different stages; they are not additive. Study independence is not modelled.',12,colour=p['muted'],width=w-40)
    elif view=='Results':
        heading(s,'Illustrative results','Example values only. The MIRIPS scoring engine is not run; no scientific data are used.')
        left,right=165,w-70;plot=right-left
        for i,(name,a,b) in enumerate(RESULTS):
            y=132+i*68;s.text(20,y+9,name)
            s.rect(left,y,plot*a/100,18,p['navy']);s.rect(left,y+23,plot*b/100,18,p['slate'])
            s.text(left+plot*a/100+7,y,a,12);s.text(left+plot*b/100+7,y+23,b,12)
        axis(s,left,right,420,100,(0,25,50,75,100),'Illustrative index (arbitrary 0–100)')
        s.rect(left,484,14,10,p['navy']);s.text(left+22,480,'Example scenario A',12)
        s.rect(left+210,484,14,10,p['slate']);s.text(left+232,480,'Example scenario B',12)
    elif view=='Exclusion reasons summary':
        heading(s,view,'Stage-specific denominators; no scientific exclusion decisions are being created.')
        left,right=255,w-130
        for title,rows,denom,top,colour in (('Title and abstract · n = 110',SCREEN_REASONS,110,130,p['navy']),
                                           ('Full-text assessment · n = 7',FT_REASONS,7,340,p['bark'])):
            s.text(20,top-26,title,14,'bold')
            for i,(label,n) in enumerate(rows):
                y=top+i*34;s.text(20,y+2,label);s.rect(left,y,(right-left)*n/denom,20,colour)
                s.text(w-20,y+2,f'{n}  ({100*n/denom:.1f}%)',12,anchor='end')
        axis(s,left,right,470,100,(0,25,50,75,100),'Share of exclusions in that stage',True)
    elif view=='Records by source':
        heading(s,view,'Fictional provider labels only; these are imported occurrences, not unique reports.')
        left,right=180,w-70
        for i,(label,n) in enumerate(SOURCES):
            y=130+i*54;s.text(20,y+5,label);s.rect(left,y,(right-left)*n/80,28,p['slate'])
            s.text(left+(right-left)*n/80+8,y+5,n,13,'bold')
        axis(s,left,right,430,80,(0,20,40,60,80),'Imported occurrences (total n = 180)')
        s.text(20,493,'No provider connection is simulated. This preview makes no API requests.',12,colour=p['muted'])
    elif view=='Screening progress by stage':
        heading(s,view,'Every row has its own denominator. Stages overlap and must not be summed.')
        left,right=245,w-120
        rows=(('Title and abstract screened',150,150),('Retrieval attempts documented',36,40),
              ('Retrieved reports assessed',27,30),('Assessed reports with a decision',27,27))
        for i,(label,n,total) in enumerate(rows):
            y=145+i*66;s.text(20,y,label,12,width=210)
            s.rect(left,y,right-left,25,p['cloud']);s.rect(left,y,(right-left)*n/total,25,p['slate'])
            s.text(w-20,y+4,f'{n} / {total}',13,'bold',anchor='end')
        axis(s,left,right,430,100,(0,25,50,75,100),'Completion within each stage',True)
        s.rect(left,492,14,10,p['slate']);s.text(left+22,488,'Completed',12)
        s.rect(left+165,492,14,10,p['cloud']);s.text(left+187,488,'Not completed',12)
    else:
        heading(s,'Illustrative workflow','Not a certified PRISMA diagram. One fictional record per report after deduplication.')
        bw=(w-100)/2;lx,rx=20,w-20-bw
        main=(('Imported occurrences',180),('Records screened',150),('Selected for retrieval',40),
              ('Reports sought for retrieval',36),('Reports retrieved',30),('Reports assessed',27),('Reports included',20))
        side=(('Duplicate occurrences removed',30),('Records excluded',110),('Not sought',4),
              ('Reports not retrieved',6),('Retrieved, not assessed',3),('Reports excluded with reasons',7))
        for i,(label,n) in enumerate(main):
            y=115+i*80;s.rect(lx,y,bw,54,p['white'],p['cloud'])
            s.text(lx+12,y+10,label,13,width=bw-55);s.text(lx+bw-12,y+16,n,16,'bold',anchor='end')
            if i<6:
                s.line(lx+bw/2,y+54,lx+bw/2,y+78,p['muted'],True)
                text,count=side[i];s.rect(rx,y,bw,54,p['offwhite'],p['cloud'])
                s.text(rx+12,y+10,text,13,width=bw-55);s.text(rx+bw-12,y+16,count,16,'bold',anchor='end')
                s.line(lx+bw,y+27,rx-2,y+27,p['muted'],True)
        s.text(rx,610,'Independent studies: not modelled',12,colour=p['muted'],width=bw)
        s.text(20,718,'Fictional examples only. No research records, decisions or PRISMA counts are changed.',12,colour=p['muted'],width=w-40)
    return s
