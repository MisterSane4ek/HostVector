using System.Globalization;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;

namespace HostVector.Desktop;

public sealed class MetricChart : Control
{
    public static readonly StyledProperty<bool> IsNetworkProperty = AvaloniaProperty.Register<MetricChart,bool>(nameof(IsNetwork));
    public bool IsNetwork { get=>GetValue(IsNetworkProperty); set=>SetValue(IsNetworkProperty,value); }
    private IReadOnlyList<NodeSample> _samples = Array.Empty<NodeSample>();
    private int _hours = 1;
    private static readonly IBrush GridBrush = new SolidColorBrush(Color.Parse("#303B42"));
    private static readonly IBrush Secondary = new SolidColorBrush(Color.Parse("#9CB8FF"));
    private static readonly Typeface Typeface = new(new FontFamily("Segoe UI, Arial"));

    public void SetData(IReadOnlyList<NodeSample> samples,int hours)
    {
        _samples=samples;_hours=hours;InvalidateVisual();
    }

    public override void Render(DrawingContext context)
    {
        base.Render(context);
        var width=Bounds.Width;var height=Bounds.Height;
        if(width<100||height<70)return;
        using var clip=context.PushClip(new Rect(0,0,width,height));
        var left=IsNetwork?43d:36d;var right=width-10;var top=12d;var bottom=height-27;
        if(right<=left)return;
        var end=(double)DateTimeOffset.UtcNow.ToUnixTimeSeconds();var start=end-_hours*3600;
        var points=_samples.Where(s=>Presentation.Valid(s.Ts)&&s.Ts>=start&&s.Ts<=end+10).OrderBy(s=>s.Ts).ToArray();
        double? Value(NodeSample s,int index)=>IsNetwork ? (index==0?s.RxMbps:s.TxMbps) : (index==0?s.Metrics?.Cpu:s.Metrics?.Ram);
        var values=points.SelectMany(s=>new[]{Value(s,0),Value(s,1)}).Where(v=>Presentation.Valid(v)&&v<=1e12).Select(v=>v!.Value).ToArray();
        var max=IsNetwork?Math.Max(1,Math.Ceiling(values.DefaultIfEmpty(0).Max()/4)*4):100;
        void Label(string str,double x,double y,int align=0)
        {
            var formatted=new FormattedText(str,CultureInfo.CurrentCulture,FlowDirection.LeftToRight,Typeface,10,Presentation.Muted);
            context.DrawText(formatted,new Point(align==1?x-formatted.Width:align==2?x-formatted.Width/2:x,y));
        }
        for(var i=0;i<5;i++)
        {
            var y=top+(bottom-top)*i/4;var v=max*(1-i/4d);
            context.DrawLine(new Pen(GridBrush,1),new Point(left,y),new Point(right,y));
            Label(IsNetwork?v.ToString("0.##",CultureInfo.CurrentCulture):v.ToString("0",CultureInfo.CurrentCulture)+"%",left-5,y-6,1);
        }
        for(var i=0;i<3;i++)
        {
            var t=start+(end-start)*i/2;
            Label(DateTimeOffset.FromUnixTimeSeconds((long)t).ToLocalTime().ToString("HH:mm"),left+(right-left)*i/2,height-19,i==0?0:i==2?1:2);
        }
        if(values.Length==0)
        {
            Label("No measurements in this range",(left+right)/2,(top+bottom)/2-5,2);return;
        }
        for(var series=0;series<2;series++)
        {
            var brush=series==0?Presentation.Accent:Secondary;
            var pen=new Pen(brush,1.8);Point? previous=null;double? previousTs=null;int segment=0;
            void Finish(){if(segment==1&&previous is Point p)context.DrawEllipse(brush,null,p,2.5,2.5);previous=null;previousTs=null;segment=0;}
            foreach(var sample in points)
            {
                var v=Value(sample,series);var ts=sample.Ts!.Value;
                if(!Presentation.Valid(v)||v>1e12){Finish();continue;}
                if(previousTs.HasValue&&(ts-previousTs.Value>90||ts<=previousTs.Value))Finish();
                var p=new Point(left+(right-left)*Math.Clamp((ts-start)/(end-start),0,1),bottom-(bottom-top)*Math.Clamp(v!.Value/max,0,1));
                if(previous is Point old)context.DrawLine(pen,old,p);
                previous=p;previousTs=ts;segment++;
            }
            Finish();
        }
    }
}
