"""Plot measured paired ratios. Run with Python 3 and Matplotlib. Uses only analysis/paired.csv."""
from pathlib import Path
import csv
from statistics import median
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FormatStrFormatter

folder=Path(__file__).resolve().parent
with (folder/'analysis/paired.csv').open(encoding='utf-8', newline='') as f:
    data=list(csv.DictReader(f))
plt.rcParams.update({'font.size':10,'font.family':'DejaVu Sans','pdf.fonttype':42,
                     'axes.spines.top':False, 'axes.spines.right':False,
                     'axes.spines.left':False, 'axes.spines.bottom':False})
navy, teal, ochre, dim, gray = '#172F4C', '#006C69','#B54815','#41586C','#DAE3EA'
names={'sequential':'Sequential', 'local_processes':'Local processes',
       'same_host_http_control':'Local HTTP', 'two_host_http':'Two-host HTTP'}

def chart(kind):
    reuse=(kind=='reuse')
    modes=list(names) if reuse else ['full','selective']
    nrows=len(modes)*3
    h=4.75 if reuse else 3.35
    fig,axes=plt.subplots(1,2,figsize=(10.45,h))
    fig.subplots_adjust(left=.208 if reuse else .176,right=.934,top=1-.42/h,bottom=.69/h,wspace=.31)
    for ax,size in zip(axes,[1,10]):
        low,high,marks=(.5,2.85,[.5,1,1.5,2,2.5]) if reuse else (.65,1.35,[.7,.85,1,1.15,1.3])
        ax.set_xlim(low,high)
        ax.set_ylim(-.6,nrows-.35)
        ax.set_xticks(marks)
        ax.xaxis.set_major_formatter(FormatStrFormatter('%.1f' if reuse else '%.2f'))
        ax.tick_params(length=0, labelsize=9.6, colors=dim, pad=4)
        ax.set_yticks([])
        ax.set_title(f'{size*585:,} histories',color=navy,fontsize=12,weight='bold',pad=10)
        ax.set_axisbelow(True)
        ax.grid(axis='x',color=gray,lw=.7)
        ax.axvline(1,color=navy,ls=(0,(3,2)),lw=1.1,zorder=1)
        ax.text(1.047,1.035,'Median',color=dim, fontsize=9.5,transform=ax.transAxes,ha='center')
        for q,pct in enumerate([1,10,100]):
            if q>0:
                ax.axhline(nrows-len(modes)*q-.5,lw=.95,c=gray,xmin=0,xmax=1)
            for i,mode in enumerate(modes):
                y=nrows-1-q*len(modes)-i
                label=names[mode] if reuse else mode.capitalize()
                if size==1:
                    ax.text(-.027,y,label,ha='right',va='center',color=navy,
                            transform=ax.get_yaxis_transform(),fontsize=10)
                    if i==0: ax.text(-(.405 if reuse else .29),y,str(pct)+'%',ha='right',
                        va='center',color=navy,weight='bold',transform=ax.get_yaxis_transform(),fontsize=10)
                points=[float(r['speedup']) for r in data if
                        r['contrast']==('vs_full' if reuse else 'vs_loopback') and
                        int(r['percent'])==pct and int(r['multiplier'])==size and
                        r['executor' if reuse else 'replay']==mode]
                assert len(points)==5
                middle=median(points)
                color=teal if middle>1 else ochre
                ax.plot([min(points),max(points)],[y,y],lw=1.15,color='#9AABBB',zorder=2)
                ax.scatter(points,[y]*5,marker='o',s=17,facecolor='white',edgecolor=dim,lw=.85,zorder=3)
                ax.scatter(middle,y,marker='D',s=37,facecolor=color,edgecolor='white',lw=.55,zorder=4)
                ax.text(1.047,y,format(middle,'.2f' if reuse else '.3f'),color=color,fontsize=10,
                        ha='center',va='center',weight='bold',transform=ax.get_yaxis_transform())
    fig.text(.53,.04,
        'Full / selective time     •     Above 1 favours selective replay' if reuse else
        'Local HTTP / two-host HTTP time     •     Above 1 favours two hosts',
        fontsize=10.4,color=navy,ha='center')
    for ext in ('pdf','png'):
        target=(folder.parent if ext=='pdf' else folder/'analysis')/('e4-'+kind+'.'+ext)
        fig.savefig(target,dpi=205,bbox_inches='tight',pad_inches=.05)
    plt.close(fig)

if __name__=='__main__':
    chart('reuse')
    chart('placement')
