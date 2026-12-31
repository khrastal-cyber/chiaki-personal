app = r'''using Windows.Media;
using System.Threading;
using Windows.Media.Core;
using Windows.Media.Playback;
using Windows.Media.MediaProperties;

using System;
using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using Windows.ApplicationModel.Activation;
using Windows.Gaming.Input;
using Windows.Security.Cryptography;
using Windows.Security.Cryptography.DataProtection;
using Windows.Storage;
using Windows.UI;
using Windows.UI.Xaml;
using Windows.UI.Xaml.Controls;
using Windows.UI.Xaml.Media;

namespace ChiakiXboxSmoke
{
    public static class Program
    {
        [MTAThread]
        public static void Main(string[] args) { Application.Start(_ => new App()); }
    }

    public sealed class App : Application
    {
        const string StoreKey = "paired-ps5-v1";
        const int PairBytes = 78;
        private TextBox ip, account, pin;
        private TextBlock coreStatus, savedStatus, result, padStatus;
        private Button pair, forget;
        private DispatcherTimer timer;
        private bool ready, busy;

        
        
        [ComImport, Guid("5B0D3235-4DBA-4D44-865E-8F1D0E4FD04D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface IAudioMemory { void GetBuffer(out IntPtr data, out uint capacity); }
        [DllImport("chiaki_uwp_probe.dll", CallingConvention=CallingConvention.Cdecl, ExactSpelling=true)]
        private static extern int chiaki_uwp_pcm_read(uint gen, IntPtr data, int frames);
        [DllImport("chiaki_uwp_probe.dll", CallingConvention=CallingConvention.Cdecl, ExactSpelling=true)]
        private static extern int chiaki_uwp_pcm_metrics(uint gen,[Out] byte[] data,int len);
        [DllImport("chiaki_uwp_probe.dll", CallingConvention=CallingConvention.Cdecl, ExactSpelling=true)]
        private static extern int chiaki_uwp_pad(uint buttons,int lx,int ly,int rx,int ry,int lt,int rt);
        [DllImport("chiaki_uwp_probe.dll", CallingConvention=CallingConvention.Cdecl, ExactSpelling=true)]
        private static extern ulong chiaki_uwp_pad_count();
        [DllImport("chiaki_uwp_probe.dll", CallingConvention=CallingConvention.Cdecl, ExactSpelling=true)]
        private static extern int chiaki_uwp_last_logs([Out] byte[] data,int len);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_start_sched(uint gen,int targetMs,int adaptiveMode,int profile,int fine,int schedule);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_sched_stats([Out] ulong[] data,int count);
        private readonly ulong[] audioSchedStats=new ulong[23];
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_engine_stats([Out] ulong[] data,int count);
        private readonly ulong[] audioEngineStats=new ulong[4];
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_lan5_stats([Out] ulong[] data,int count);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_ultra_stats([Out] ulong[] data,int count);
        private readonly ulong[] audioLan5Stats=new ulong[12];
        private readonly ulong[] audioUltraStats=new ulong[10];
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_guard_stats([Out] ulong[] data,int count);
        private readonly ulong[] guardStats=new ulong[6];
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_lan3_stats([Out] ulong[] data,int count);
        private readonly ulong[] audioLan3Stats=new ulong[7];
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern void chiaki_audio_stop();
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_audio_stats([Out] ulong[] data,int count);
                private readonly ulong[] nativeAudioStats=new ulong[24];
        private volatile string audioError="";
        private string audioState="Idle";
        private readonly byte[] audioStats=new byte[88], logBytes=new byte[512];
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_haptics_read([Out] ulong[] data,int count,int lt,int rt,int strength,int detail,int triggers);
        private ComboBox hapMode,hapStrength,hapDetail,hapTrigger;
        private Button hapTestButton;
        private TextBlock hapStatus;
        private DispatcherTimer hapTimer;
        private CheckBox fastHaptics;
        private long lastFastHaptic;
        private Gamepad vibratingPad;
        private GamepadVibration lastVibration;
        private readonly ulong[] hapStats=new ulong[12];
        private bool hapTestRunning;
        private int hapTestGeneration;
        private string hapError="";
        private long hapPollLast,hapPollCount;
        private double hapPollSum,hapPollMax;
        private static int HapticSetting(string key,int fallback,int max){
            var values=ApplicationData.Current.LocalSettings.Values;
            if(values.ContainsKey(key)&&values[key] is int){int v=(int)values[key];if(v>=0&&v<=max)return v;}
            return fallback;
        }
        private static ComboBox HapticPercent(string header,int max,int initial){
            var c=new ComboBox{Header=header,MinWidth=138,Margin=new Thickness(6,0,0,0)};
            for(int i=0;i<=max;i+=10)c.Items.Add(i+"%");c.SelectedIndex=initial;return c;
        }
        private void BuildHaptics(StackPanel panel){
            panel.Children.Add(Text("Controller haptics",21));
            var line=new StackPanel{Orientation=Orientation.Horizontal};
            hapMode=new ComboBox{Header="Mode",MinWidth=205};
            hapMode.Items.Add("Off");hapMode.Items.Add("Standard rumble");hapMode.Items.Add("Enhanced Tight (DualSense)");hapMode.Items.Add("Enhanced Legacy (v0.0.23)");hapMode.Items.Add("Enhanced Precision (experimental)");hapMode.SelectedIndex=HapticSetting("hap-mode-v1",2,4);
            hapStrength=HapticPercent("Strength",200,HapticSetting("hap-strength-v1",10,20));
            hapDetail=HapticPercent("Detail",100,HapticSetting("hap-detail-v1",7,10));
            hapTrigger=HapticPercent("Trigger vibration",100,HapticSetting("hap-trigger-v1",8,10));
            line.Children.Add(hapMode);line.Children.Add(hapStrength);line.Children.Add(hapDetail);line.Children.Add(hapTrigger);panel.Children.Add(line);
            hapStatus=Text("Haptics: ready for motor test",15,true);panel.Children.Add(hapStatus);
            hapTestButton=new Button{Content="Test four vibration motors (no PS5)",FontSize=18};hapTestButton.Click+=HapticTestClicked;panel.Children.Add(hapTestButton);
            hapMode.SelectionChanged+=(_,__)=>SaveHaptics();hapStrength.SelectionChanged+=(_,__)=>SaveHaptics();hapDetail.SelectionChanged+=(_,__)=>SaveHaptics();hapTrigger.SelectionChanged+=(_,__)=>SaveHaptics();SaveHaptics();
        }
        private void SaveHaptics(){
            var v=ApplicationData.Current.LocalSettings.Values;
            v["hap-mode-v1"]=hapMode.SelectedIndex;v["hap-strength-v1"]=hapStrength.SelectedIndex;v["hap-detail-v1"]=hapDetail.SelectedIndex;v["hap-trigger-v1"]=hapTrigger.SelectedIndex;
            hapStrength.IsEnabled=hapMode.SelectedIndex!=0&&!busy;hapDetail.IsEnabled=hapTrigger.IsEnabled=hapMode.SelectedIndex>=2&&!busy;
        }
        private void StopHaptics(){
            if(vibratingPad!=null){try{vibratingPad.Vibration=new GamepadVibration();}catch{}vibratingPad=null;}
            lastVibration=new GamepadVibration();
        }
        private void CancelHapticTest(){++hapTestGeneration;StopHaptics();}
        private void ApplyHaptics(Gamepad pad,double l,double r,double lt,double rt){
            if(vibratingPad!=null&&!vibratingPad.Equals(pad))StopHaptics();
            bool same=vibratingPad!=null;
            var v=new GamepadVibration{LeftMotor=l,RightMotor=r,LeftTrigger=lt,RightTrigger=rt};
            bool zero=l==0&&r==0&&lt==0&&rt==0;
            if(same&&!zero&&Math.Abs(l-lastVibration.LeftMotor)<.008&&Math.Abs(r-lastVibration.RightMotor)<.008&&Math.Abs(lt-lastVibration.LeftTrigger)<.008&&Math.Abs(rt-lastVibration.RightTrigger)<.008)return;
            if(zero){StopHaptics();return;}
            vibratingPad=pad;pad.Vibration=v;lastVibration=v;
        }
        private void PollHaptics(){
            if(hapTestRunning)return;
            if(!active||busy||suspended||!windowActive||exitOpen||exitGuard||videoRoot.Visibility!=Visibility.Visible||Gamepad.Gamepads.Count==0||hapMode.SelectedIndex==0){hapPollLast=0;StopHaptics();return;}
            try{
                long tick=System.Diagnostics.Stopwatch.GetTimestamp();
                if(hapPollLast!=0){double gap=(tick-hapPollLast)*1000.0/System.Diagnostics.Stopwatch.Frequency;hapPollSum+=gap;hapPollCount++;hapPollMax=Math.Max(hapPollMax,gap);}
                hapPollLast=tick;
                var pad=Gamepad.Gamepads[0];var read=pad.GetCurrentReading();
                int rc=chiaki_uwp_haptics_read(hapStats,hapStats.Length,Trigger(read.LeftTrigger),Trigger(read.RightTrigger),hapStrength.SelectedIndex*10,hapDetail.SelectedIndex*10,hapTrigger.SelectedIndex*10);
                if(rc!=0){StopHaptics();hapError="native error "+rc;return;}
                ApplyHaptics(pad,hapStats[0]/1000.0,hapStats[1]/1000.0,hapStats[2]/1000.0,hapStats[3]/1000.0);hapError="";
            }catch(Exception ex){StopHaptics();hapError=Error(ex);}
        }
        private string HapticDiagnostics(){
            string mode=hapMode.SelectedIndex==4?"Precision":hapMode.SelectedIndex==3?"Legacy":hapMode.SelectedIndex==2?"Tight":hapMode.SelectedIndex==1?"Standard":"Off";
            return $"Haptics {mode} | rumble {hapStats[4]} / PCM {hapStats[5]} / trigger {hapStats[6]} / bad {hapStats[7]} | source {hapStats[8]}\nMotor L/R {hapStats[0]/10.0:F0}/{hapStats[1]/10.0:F0}% LT/RT {hapStats[2]/10.0:F0}/{hapStats[3]/10.0:F0}% | effect {hapStats[9]:X2}/{hapStats[10]:X2} | poll {(hapPollCount>0?hapPollSum/hapPollCount:0):F1}/{hapPollMax:F1}ms"+(hapError.Length>0?" | "+hapError:"");
        }
        private async Task HapticPulse(Gamepad pad,int gen,string label,double l,double r,double lt,double rt,int ms){
            if(gen!=hapTestGeneration||suspended||!windowActive||Gamepad.Gamepads.Count==0||!Gamepad.Gamepads[0].Equals(pad))throw new OperationCanceledException();
            hapStatus.Text="Testing: "+label;ApplyHaptics(pad,l,r,lt,rt);await Task.Delay(ms);StopHaptics();await Task.Delay(130);
        }
        private async void HapticTestClicked(object sender,RoutedEventArgs e){
            if(busy||active||suspended||!windowActive)return;
            if(Gamepad.Gamepads.Count==0){hapStatus.Text="No Xbox gamepad detected.";return;}
            var pad=Gamepad.Gamepads[0];int gen=++hapTestGeneration;hapTestRunning=true;busy=true;UpdateButtons();
            try{
                await HapticPulse(pad,gen,"left grip",.65,0,0,0,280);
                await HapticPulse(pad,gen,"right grip",0,.65,0,0,280);
                await HapticPulse(pad,gen,"left trigger",0,0,.65,0,280);
                await HapticPulse(pad,gen,"right trigger",0,0,0,.65,280);
                for(int i=1;i<=4;i++)await HapticPulse(pad,gen,"layered pulse "+i,.14*i,.10*i,.08*i,.12*i,100);
                hapStatus.Text=gen==hapTestGeneration?"Four-motor test complete. Verify each motor by feel.":"Haptic test canceled.";
            }catch(OperationCanceledException){hapStatus.Text="Haptic test canceled.";}
            catch(Exception ex){hapStatus.Text="Haptic test error: "+Error(ex);}
            finally{StopHaptics();hapTestRunning=false;busy=false;UpdateButtons();RestoreHomeFocus(sender as Control);}
        }

        // Raw gamepad menu: no virtual pointer and no input forwarded to PS5.
        private Grid exitOverlay;
        private Border exitPanel,confirmPanel;
        private Border[] exitCells,confirmCells;
        private TextBlock confirmVerb,hudMenuState,hudPageHint,confirmTitle,confirmMessage;
        private int exitPageStick;
        private bool exitOpen,exitArmed,exitGuard;
        private int exitSelection,exitStick,confirmAction=-1,confirmSelection;
        private GamepadButtons exitPrev;
        private bool shortcutWaiting,shortcutPsPulse;
        private int shortcutAt,shortcutPsAt;
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern void chiaki78_hud(int on);
        private bool hudEnabled;
        private ComboBox hudStyle;
        private static SolidColorBrush ExitBrush(byte a,byte r,byte g,byte b){return new SolidColorBrush(Color.FromArgb(a,r,g,b));}
        private TextBlock ExitText(string value,double size){
            return new TextBlock{Text=value,FontSize=size,Foreground=White,TextWrapping=TextWrapping.Wrap,VerticalAlignment=VerticalAlignment.Center};
        }
        private Border ExitCell(UIElement child){
            var body=new Border{Child=child,CornerRadius=new CornerRadius(27),Padding=new Thickness(19,0,19,0)};
            return new Border{Child=body,Padding=new Thickness(3),CornerRadius=new CornerRadius(32),BorderThickness=new Thickness(2),Height=64};
        }
        private Border StreamPanel(double width){
            return new Border{Width=width,VerticalAlignment=VerticalAlignment.Center,
                Background=ExitBrush(242,9,20,41),BorderBrush=ExitBrush(85,179,210,255),
                BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(28),Padding=new Thickness(22,24,22,21)};
        }
        private StackPanel StreamKeys(string back){
            var keys=new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Center,
                VerticalAlignment=VerticalAlignment.Center,Spacing=9,Margin=new Thickness(0,18,0,0)};
            foreach(var key in new[]{"A","B"}){
                var letter=ExitText(key,15);letter.HorizontalAlignment=HorizontalAlignment.Center;
                keys.Children.Add(new Border{Width=26,Height=26,CornerRadius=new CornerRadius(13),BorderBrush=White,BorderThickness=new Thickness(1),Child=letter});
                var label=ExitText(key=="A"?"Select":back,17);
                if(key=="A")label.Margin=new Thickness(0,0,18,0);
                keys.Children.Add(label);
            }
            return keys;
        }
        private Border StreamAction(string glyph,string title,bool hud=false){
            var line=new Grid();
            line.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(39)});
            line.ColumnDefinitions.Add(new ColumnDefinition());
            line.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
            var icon=ExitText(glyph,21);icon.FontFamily=new FontFamily("Segoe MDL2 Assets");line.Children.Add(icon);
            var label=ExitText(title,20);Grid.SetColumn(label,1);line.Children.Add(label);
            if(hud){
                
                hudMenuState=ExitText("Off",17);hudMenuState.FontWeight=Windows.UI.Text.FontWeights.SemiBold;
                Grid.SetColumn(hudMenuState,2);line.Children.Add(hudMenuState);
            }
            return ExitCell(line);
        }
        private void BuildExitMenu(){
            exitOverlay=new Grid{Visibility=Visibility.Collapsed,IsHitTestVisible=false};
            var surface=new Grid{Width=1440,Height=810};
            exitPanel=StreamPanel(382);exitPanel.HorizontalAlignment=HorizontalAlignment.Right;exitPanel.Margin=new Thickness(0,0,64,0);
            var items=new StackPanel();
            var caption=ExitText("CHIAKI PACE",14);caption.CharacterSpacing=165;
            caption.Foreground=ExitBrush(255,161,199,255);caption.Margin=new Thickness(21,4,0,1);items.Children.Add(caption);
            var title=ExitText("Remote Play",34);title.FontWeight=Windows.UI.Text.FontWeights.Light;
            title.Margin=new Thickness(19,0,0,16);items.Children.Add(title);
            exitCells=new[]{StreamAction("\uE768","Resume game"),StreamAction("\uE9D9","Performance HUD",true),
                StreamAction("\uE8BB","Disconnect"),StreamAction("\uE7E8","Rest Mode & Exit")};
            items.Children.Add(exitCells[0]);items.Children.Add(exitCells[1]);
            hudPageHint=ExitText("",16);hudPageHint.Foreground=ExitBrush(255,180,210,248);
            hudPageHint.TextAlignment=TextAlignment.Center;hudPageHint.Margin=new Thickness(0,4,0,5);items.Children.Add(hudPageHint);
            items.Children.Add(new Border{Height=1,Background=ExitBrush(59,195,216,255),Margin=new Thickness(20,12,20,12)});
            items.Children.Add(exitCells[2]);items.Children.Add(exitCells[3]);items.Children.Add(StreamKeys("Resume"));
            exitPanel.Child=items;surface.Children.Add(exitPanel);
            confirmPanel=StreamPanel(510);confirmPanel.HorizontalAlignment=HorizontalAlignment.Center;
            confirmPanel.Visibility=Visibility.Collapsed;
            var content=new StackPanel();confirmTitle=ExitText("Disconnect?",32);
            confirmTitle.FontWeight=Windows.UI.Text.FontWeights.Light;confirmTitle.TextAlignment=TextAlignment.Center;content.Children.Add(confirmTitle);
            confirmMessage=ExitText("",20);confirmMessage.Foreground=ExitBrush(255,204,222,249);
            confirmMessage.TextAlignment=TextAlignment.Center;confirmMessage.Margin=new Thickness(30,12,30,23);content.Children.Add(confirmMessage);
            var row=new Grid();row.ColumnDefinitions.Add(new ColumnDefinition());row.ColumnDefinitions.Add(new ColumnDefinition());
            var no=ExitText("Cancel",20);no.TextAlignment=TextAlignment.Center;var yes=confirmVerb=ExitText("Confirm",20);yes.TextAlignment=TextAlignment.Center;
            confirmCells=new[]{ExitCell(no),ExitCell(yes)};confirmCells[0].Margin=new Thickness(0,0,4,0);confirmCells[1].Margin=new Thickness(4,0,0,0);
            Grid.SetColumn(confirmCells[1],1);foreach(var cell in confirmCells)row.Children.Add(cell);content.Children.Add(row);
            content.Children.Add(StreamKeys("Cancel"));confirmPanel.Child=content;surface.Children.Add(confirmPanel);
            exitOverlay.Children.Add(new Viewbox{Child=surface,Stretch=Stretch.Uniform});videoRoot.Children.Add(exitOverlay);
        }
        private void PaintCells(Border[] cells,int selection){
            for(int i=0;i<cells.Length;i++){
                bool on=i==selection;
                var body=(Border)cells[i].Child;
                cells[i].BorderBrush=on?White:ExitBrush(0,0,0,0);
                body.Background=on?White:ExitBrush(66,70,100,150);
                var ink=on?ExitBrush(255,10,18,32):White;
                var line=body.Child as Grid;
                if(line==null)((TextBlock)body.Child).Foreground=ink;
                else foreach(TextBlock text in line.Children)text.Foreground=ink;
            }
        }
        private void PaintExitMenu(){
            hudMenuState.Text=hudEnabled?"On":"Off";
            bool detail=HudDetailed();
            hudPageHint.Visibility=detail?Visibility.Visible:Visibility.Collapsed;
            if(detail)hudPageHint.Text="‹   "+(hudPage+1)+" / "+HudPageNames.Length+"    "+HudPageNames[hudPage]+"   ›";
            bool confirming=confirmAction>=0;
            exitPanel.Visibility=confirming?Visibility.Collapsed:Visibility.Visible;
            confirmPanel.Visibility=confirming?Visibility.Visible:Visibility.Collapsed;
            PaintCells(exitCells,exitSelection);PaintCells(confirmCells,confirmSelection);
            if(confirming){confirmVerb.Text=confirmAction==3?"Rest Mode":"Disconnect";
                confirmTitle.Text=confirmAction==3?"Rest mode & exit?":"Disconnect?";
                confirmMessage.Text=confirmAction==3?"Put your PS5 into rest mode and end the session?":"End the session? Your PS5 will remain on.";}
        }
        private static bool MenuNeutral(GamepadReading r){return r.Buttons==GamepadButtons.None&&Math.Abs(r.LeftThumbstickX)<.35&&Math.Abs(r.LeftThumbstickY)<.35;}
        private void OpenExitMenu(){
            if(exitOpen||busy||!active||suspended||!windowActive)return;
            NeutralPad();StopHaptics();ResetChord();chordHeld=false;
            exitSelection=0;confirmAction=-1;confirmSelection=0;exitArmed=false;exitPrev=GamepadButtons.None;exitStick=0;exitPageStick=0;exitOpen=true;
            PaintExitMenu();exitOverlay.Visibility=Visibility.Visible;
        }
        private void CloseExitMenu(){
            if(!exitOpen)return;
            exitOpen=false;exitArmed=false;confirmAction=-1;exitGuard=true;exitPrev=GamepadButtons.None;exitStick=0;exitPageStick=0;
            exitOverlay.Visibility=Visibility.Collapsed;ResetChord();chordHeld=false;NeutralPad();
        }
        private void CancelConfirmation(){confirmAction=-1;confirmSelection=0;exitArmed=false;PaintExitMenu();}
        private void PollExitMenu(GamepadReading r){
            NeutralPad();var b=r.Buttons;
            if(!exitArmed){if(MenuNeutral(r)){exitArmed=true;exitPrev=b;exitStick=0;exitPageStick=0;}return;}
            var pressed=b&~exitPrev;exitPrev=b;
            bool confirming=confirmAction>=0;
            double axis=confirming?r.LeftThumbstickX:-r.LeftThumbstickY;
            int stick=axis>.65?1:axis<-.65?-1:0;
            bool left=Has(pressed,confirming?GamepadButtons.DPadLeft:GamepadButtons.DPadUp)||(stick==-1&&exitStick!=-1);
            bool right=Has(pressed,confirming?GamepadButtons.DPadRight:GamepadButtons.DPadDown)||(stick==1&&exitStick!=1);exitStick=stick;
            if(Has(pressed,GamepadButtons.B)){if(confirming)CancelConfirmation();else CloseExitMenu();return;}
            if(left!=right){if(confirming)confirmSelection=Math.Max(0,Math.Min(1,confirmSelection+(right?1:-1)));else exitSelection=Math.Max(0,Math.Min(3,exitSelection+(right?1:-1)));PaintExitMenu();}
            int pageStick=r.LeftThumbstickX>.65?1:r.LeftThumbstickX<-.65?-1:0;
            bool pageLeft=Has(pressed,GamepadButtons.DPadLeft)||(pageStick==-1&&exitPageStick!=-1);
            bool pageRight=Has(pressed,GamepadButtons.DPadRight)||(pageStick==1&&exitPageStick!=1);
            exitPageStick=pageStick;
            if(!confirming&&exitSelection==1&&HudDetailed()&&!left&&!right&&(pageLeft||pageRight)){
                if(pageLeft!=pageRight){hudPage=(hudPage+(pageRight?1:-1)+HudPageNames.Length)%HudPageNames.Length;
                    ApplicationData.Current.LocalSettings.Values["hud-page-v1"]=hudPage;UpdateHudView();PaintExitMenu();}
                return;
            }
            if(left||right||!Has(pressed,GamepadButtons.A))return;
            if(confirming){if(confirmSelection==0){CancelConfirmation();return;}ConfirmExitMenu();return;}
            if(exitSelection==0){CloseExitMenu();return;}
            if(exitSelection==1){SetHudEnabled(!hudEnabled);PaintExitMenu();return;}
            confirmAction=exitSelection;confirmSelection=0;exitArmed=false;PaintExitMenu();
        }
        private async void ConfirmExitMenu(){
            if(!exitOpen||!exitArmed||busy||!active||suspended||confirmAction<2||confirmSelection!=1)return;
            bool sleep=confirmAction==3;CloseExitMenu();streamOperation=DisconnectAsync(sleep);await streamOperation;
        }
        private void SetHudEnabled(bool enabled){
            hudEnabled=enabled;chiaki78_hud(enabled?1:0);
            ResetTraffic();rxWindowStarted=false;netWindow.Clear();tenRate=sixtyRate=-1;
            netStatsOk=false;peakRate=rate=sampleRate=0;ResetHudSnapshot();
            ApplicationData.Current.LocalSettings.Values["hud-visible-v1"]=enabled;ApplyHudLayout();
        }
        private static readonly string[] HudPageNames={"Video","Presentation","Queue / receive","Pipeline timing","HDR / FSR","Network","Audio","Controller","Video Lab","Frame Pacing"};
        private int hudPage;
        private string[] hudPages;
        private string hudCompactTitle="Waiting for video",hudCompactBody="",hudError="";
        private TextBlock videoHudTitle;
        private bool HudDetailed(){return hudStyle!=null&&hudStyle.SelectedIndex==1;}
        private void ResetHudSnapshot(){hudPages=null;hudCompactTitle="Waiting for video";hudCompactBody="";hudError="";UpdateHudView();}
        private void UpdateHudView(){
            if(videoBar==null||!hudEnabled)return;
            string title,body;
            if(hudError.Length>0){title="GPU status";body=hudError;}
            else if(HudDetailed()){title="PERFORMANCE  /  "+HudPageNames[hudPage]+"   "+(hudPage+1)+"/"+HudPageNames.Length;body=hudPages==null?"Waiting for diagnostics...":hudPages[hudPage];}
            else{title=hudCompactTitle;body=hudCompactBody;}
            if(videoHudTitle.Text!=title)videoHudTitle.Text=title;
            if(videoHud.Text!=body)videoHud.Text=body;
        }
        private void ResizeHud(){
            if(videoBar==null||videoRoot==null||videoRoot.ActualWidth<=0)return;
            double width=videoRoot.ActualWidth;
            videoBar.MaxWidth=Math.Max(120,Math.Min(HudDetailed()?850:620,width*(HudDetailed() ? 0.82 : 0.78)));
        }
        private void ApplyHudLayout(){
            if(videoBar==null)return;
            bool detail=HudDetailed();
            videoBar.HorizontalAlignment=HorizontalAlignment.Left;
            videoBar.VerticalAlignment=VerticalAlignment.Top;
            videoBar.Margin=new Thickness(18,18,18,18);
            videoBar.Padding=detail?new Thickness(10,7,10,7):new Thickness(9,5,9,5);
            videoHudTitle.FontSize=detail?12:17;
            videoHud.FontSize=detail?13:12;
            videoBar.Visibility=hudEnabled?Visibility.Visible:Visibility.Collapsed;
            ResizeHud();UpdateHudView();
        }
        private void BuildHudSettings(StackPanel panel){
            var values=ApplicationData.Current.LocalSettings.Values;
            hudEnabled=values.ContainsKey("hud-visible-v1")&&values["hud-visible-v1"] is bool&&(bool)values["hud-visible-v1"];
            hudPage=values.ContainsKey("hud-page-v1")&&values["hud-page-v1"] is int?Math.Max(0,Math.Min(HudPageNames.Length-1,(int)values["hud-page-v1"])):0;
            panel.Children.Add(Text("Advanced / HUD",18,true));
            hudStyle=new ComboBox{Header="Performance HUD style",MinWidth=210};
            hudStyle.Items.Add("Compact");hudStyle.Items.Add("Detailed");
            hudStyle.SelectedIndex=values.ContainsKey("hud-style-v1")&&values["hud-style-v1"] is int&&(int)values["hud-style-v1"]==1?1:0;
            hudStyle.SelectionChanged+=(_,__)=>{values["hud-style-v1"]=hudStyle.SelectedIndex;ApplyHudLayout();};
            panel.Children.Add(hudStyle);
            panel.Children.Add(Text("Toggle HUD in the streaming menu only (LB + RB + View + Menu). In Detailed mode, highlight Performance HUD and press Left / Right to change page.",14,true));
        }
        private void RestoreHomeFocus(Control target){
            if(suspended||!windowActive||homeView==null||homeView.Visibility!=Visibility.Visible||target==null||!target.IsEnabled||target.Visibility!=Visibility.Visible)return;
            if(consoleCard!=null){
                if(!settingsOpen&&target==restButton&&!CanRestHome())target=active?disconnect:connect;
                if(settingsOpen&&target==consoleCard)target=settingsTabs[settingsIndex];
            }
            target.Focus(FocusState.Keyboard);
        }
        private void SendShortcutPsPulse(){
            int rc=SendPadMeasured(1u<<15,0,0,0,0,0,0);neutralSent=false;
            if(rc>0)inputError="Pad error: "+rc;
        }
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_stream_sleep();
        private async Task<string> RequestConsoleSleep(){
            int rc=await Task.Run(()=>chiaki_uwp_stream_sleep());
            if(rc!=0)return " PS5 rest request failed ("+rc+").";
            // This API queues the control message; don't tear down immediately.
            var clock=System.Diagnostics.Stopwatch.StartNew();var state=new byte[13*8];
            while(clock.ElapsedMilliseconds<2500){
                if(chiaki_uwp_stream_stats(state,state.Length)==0&&BitConverter.ToUInt64(state,0)==4){
                    if(BitConverter.ToUInt64(state,8)==12)return " PS5 reported remote shutdown.";
                    return " PS5 rest requested; final power state not confirmed.";
                }
                await Task.Delay(100);
            }
            return " PS5 rest requested; final power state not confirmed.";
        }

        // HA is a pre-connect notification only. No polling or stream-end work.
        private ToggleSwitch haEnabled;
        private PasswordBox haUrl;
        private Button haTest;
        private TextBlock haStatus;
        private const string HaEnabledKey="ha-enabled-v1", HaUrlKey="ha-start-url-v1";
        private const int HaAttemptMs=700, HaRetryDelayMs=100;
        private void BuildHomeAssistant(StackPanel panel){
            panel.Children.Add(Text("Home Assistant",21));
            haEnabled=new ToggleSwitch{Header="Enable Home Assistant Integration",IsOn=false};
            haUrl=new PasswordBox{Header="Stream Start Webhook URL",PlaceholderText="http://192.168.x.x:8123/api/webhook/…",MaxLength=2048,PasswordRevealMode=PasswordRevealMode.Peek,FontSize=18};
            haTest=new Button{Content="Test Connection",FontSize=18};
            haStatus=Text("HA: disabled",15,true);
            try{
                var v=ApplicationData.Current.LocalSettings.Values;
                if(v.ContainsKey(HaEnabledKey)&&v[HaEnabledKey] is bool)haEnabled.IsOn=(bool)v[HaEnabledKey];
                if(v.ContainsKey(HaUrlKey)&&v[HaUrlKey] is string)haUrl.Password=(string)v[HaUrlKey];
                haStatus.Text=haEnabled.IsOn?"HA: enabled (not tested)":"HA: disabled";
            }catch{haEnabled.IsOn=false;haStatus.Text="HA: settings unavailable; disabled";}
            panel.Children.Add(haEnabled);panel.Children.Add(haUrl);panel.Children.Add(haTest);
            panel.Children.Add(Text("Test sends the real start POST and may trigger your automation. No end notification.",15,true));
            panel.Children.Add(haStatus);
            haEnabled.Toggled+=(_,__)=>SaveHaSettings();haUrl.PasswordChanged+=(_,__)=>SaveHaSettings();haTest.Click+=HaTestClicked;
            UpdateHaControls();
        }
        private void SaveHaSettings(){
            try{
                var v=ApplicationData.Current.LocalSettings.Values;
                v[HaEnabledKey]=haEnabled.IsOn;v[HaUrlKey]=haUrl.Password.Trim();
                haStatus.Text=haEnabled.IsOn?"HA: enabled (not tested)":"HA: disabled";
            }catch{haStatus.Text="HA: could not save local settings";}
            UpdateHaControls();
        }
        private void UpdateHaControls(){
            if(haEnabled==null)return;
            haEnabled.IsEnabled=!busy&&!active;
            haUrl.IsEnabled=haTest.IsEnabled=!busy&&!active&&haEnabled.IsOn;
        }
        private static bool HaValidUrl(string value,out Uri uri){
            return Uri.TryCreate(value,UriKind.Absolute,out uri)&&
                (uri.Scheme=="http"||uri.Scheme=="https")&&!String.IsNullOrEmpty(uri.Host)&&
                String.IsNullOrEmpty(uri.UserInfo)&&String.IsNullOrEmpty(uri.Fragment);
        }
        // Never return an exception message, response body, or request URI to the UI/log.
        private static async Task<int> HaSendOnceAsync(Uri uri,CancellationToken token){
            try{
                token.ThrowIfCancellationRequested();
                using(var filter=new Windows.Web.Http.Filters.HttpBaseProtocolFilter()){
                    filter.AllowAutoRedirect=false;filter.AllowUI=false;
                    using(var client=new Windows.Web.Http.HttpClient(filter))
                    using(var request=new Windows.Web.Http.HttpRequestMessage(Windows.Web.Http.HttpMethod.Post,uri)){
                        request.Content=new Windows.Web.Http.HttpStringContent("{}",Windows.Storage.Streams.UnicodeEncoding.Utf8,"application/json");
                        token.ThrowIfCancellationRequested();
                        using(var response=await client.SendRequestAsync(request,Windows.Web.Http.HttpCompletionOption.ResponseHeadersRead).AsTask(token).ConfigureAwait(false)){
                            return (int)response.StatusCode;
                        }
                    }
                }
            }catch(OperationCanceledException){return -2;}
            catch{return -1;}
        }
        private static async Task<int> HaAttemptAsync(Uri uri){
            using(var cts=new CancellationTokenSource()){
                var pending=HaSendOnceAsync(uri,cts.Token);
                if(await Task.WhenAny(pending,Task.Delay(HaAttemptMs)).ConfigureAwait(false)==pending)
                    return await pending.ConfigureAwait(false);
                // The send task handles cancellation/faults and disposes its HTTP objects.
                // Do not wait indefinitely for the network stack to finish cancellation.
                try{cts.Cancel();}catch{}
                return -2;
            }
        }
        private static async Task<string> HaNotifyAsync(string value){
            try{
                Uri uri;if(!HaValidUrl(value,out uri))return "HA: invalid HTTP/HTTPS URL";
                for(int attempt=1;attempt<=2;attempt++){
                    int code=await HaAttemptAsync(uri).ConfigureAwait(false);
                    if(code>=200&&code<300)return "HA: HTTP "+code+" (attempt "+attempt+")";
                    bool retry=code<0||code==408||(code>=500&&code<=599);
                    if(attempt==1&&retry){await Task.Delay(HaRetryDelayMs).ConfigureAwait(false);continue;}
                    return code==-2?"HA: timeout ("+attempt+" attempts)":code<0?"HA: network/TLS error ("+attempt+" attempts)":"HA: HTTP "+code+" (request failed)";
                }
            }catch{}
            return "HA: notification unavailable";
        }
        private async void HaTestClicked(object sender,RoutedEventArgs e){
            if(busy||active||suspended||!haEnabled.IsOn)return;
            string value=haUrl.Password.Trim();
            busy=true;UpdateButtons();haStatus.Text="HA: sending test POST...";
            try{haStatus.Text=await Task.Run(()=>HaNotifyAsync(value));}
            catch{haStatus.Text="HA: test unavailable";}
            finally{busy=false;UpdateButtons();RestoreHomeFocus(sender as Control);}
        }
        private async Task NotifyHaBeforeConnectAsync(){
            if(!haEnabled.IsOn)return;
            try{
                string value=haUrl.Password.Trim();haStatus.Text="HA: sending start POST...";
                haStatus.Text=await Task.Run(()=>HaNotifyAsync(value));
            }catch{haStatus.Text="HA: notification unavailable";}
        }

        private DispatcherTimer inputTimer;
        private CheckBox fastInput;
        // Native pad calls and all chord/UI state remain on the UI thread.
        // The worker timer only requests a poll; never enqueue more than one.
        private sealed class InputPump {
            public Windows.System.Threading.ThreadPoolTimer Timer;
            public int Pending,Stopped,Errors;
            public long Coalesced;
        }
        private InputPump inputPump;
        private bool fastInputFailed;
        private long inputNotReady,inputOtherFail;private int inputLastRc;
        private long inputLast,lastFastTick,inputPollN,inputGapN,inputGap16,inputGap25;
        private long inputSendN,inputSendOk,inputSendFail,inputDispatchN,inputSkipped,inputFallback;
        private double inputGapSum,inputGapMax,inputSendSum,inputSendMax,inputDispatchSum,inputDispatchMax;
        private static long InputNow(){return System.Diagnostics.Stopwatch.GetTimestamp();}
        private static double InputMs(long a,long b){return (b-a)*1000.0/System.Diagnostics.Stopwatch.Frequency;}
        private bool CanFastInput(){return active&&!busy&&!suspended&&windowActive&&videoRoot!=null&&videoRoot.Visibility==Visibility.Visible&&fastInput!=null&&fastInput.IsChecked==true&&!fastInputFailed;}
        private void StopFastInput(){
            var p=inputPump;inputPump=null;lastFastTick=0;
            if(p==null)return;
            Interlocked.Exchange(ref p.Stopped,1);
            inputSkipped+=Interlocked.Read(ref p.Coalesced);
            try{if(p.Timer!=null)p.Timer.Cancel();}catch{}
        }
        private void ResetInputMetrics(){
            StopFastInput();fastInputFailed=false;inputError="";
            inputLast=inputPollN=inputGapN=inputGap16=inputGap25=0;lastFastHaptic=0;inputNotReady=inputOtherFail=0;inputLastRc=0;
            inputSendN=inputSendOk=inputSendFail=inputDispatchN=inputSkipped=inputFallback=0;
            inputGapSum=inputGapMax=inputSendSum=inputSendMax=inputDispatchSum=inputDispatchMax=0;
        }
        private void StartFastInput(){
            if(inputPump!=null||!CanFastInput())return;
            var p=new InputPump();var dispatcher=Window.Current.Dispatcher;inputPump=p;
            lastFastTick=InputNow();
            try{
                p.Timer=Windows.System.Threading.ThreadPoolTimer.CreatePeriodicTimer(async t=>{
                    if(Volatile.Read(ref p.Stopped)!=0)return;
                    if(Interlocked.CompareExchange(ref p.Pending,1,0)!=0){Interlocked.Increment(ref p.Coalesced);return;}
                    long queued=InputNow();
                    try{
                        if(Volatile.Read(ref p.Stopped)!=0)return;
                        await dispatcher.RunAsync(Windows.UI.Core.CoreDispatcherPriority.Normal,()=>{
                            // A cancelled or previous-session callback must never send input.
                            if(inputPump!=p||!CanFastInput()||Volatile.Read(ref p.Stopped)!=0)return;
                            long now=InputNow();lastFastTick=now;
                            double delay=InputMs(queued,now);inputDispatchN++;inputDispatchSum+=delay;inputDispatchMax=Math.Max(inputDispatchMax,delay);
                            PollInput();
                            if(fastHaptics!=null&&fastHaptics.IsChecked==true){lastFastHaptic=InputNow();PollHaptics();}
                        });
                    }catch{Interlocked.Increment(ref p.Errors);}
                    finally{Interlocked.Exchange(ref p.Pending,0);}
                },TimeSpan.FromMilliseconds(4));
            }catch{fastInputFailed=true;StopFastInput();}
        }
        private void InputTick(){
            // Retain the 8ms UI timer as a fallback/watchdog. No worker touches the core.
            if(!CanFastInput()){StopFastInput();PollInput();return;}
            if(inputPump==null){StartFastInput();PollInput();return;}
            if(Volatile.Read(ref inputPump.Errors)>0){fastInputFailed=true;StopFastInput();inputFallback++;PollInput();return;}
            // This cannot unblock a stalled UI thread. It only covers a slow/failed timer.
            if(lastFastTick==0||InputMs(lastFastTick,InputNow())>24){inputFallback++;PollInput();}
        }
        private void RecordInputPoll(){
            long now=InputNow();inputPollN++;
            if(inputLast!=0){double gap=InputMs(inputLast,now);inputGapN++;inputGapSum+=gap;inputGapMax=Math.Max(inputGapMax,gap);if(gap>16)inputGap16++;if(gap>25)inputGap25++;}
            inputLast=now;
        }
        private int SendPadMeasured(uint buttons,int lx,int ly,int rx,int ry,int lt,int rt){
            long start=InputNow();inputSendN++;
            try{int rc=chiaki_uwp_pad(buttons,lx,ly,rx,ry,lt,rt);if(rc==0)inputSendOk++;else{inputSendFail++;inputLastRc=rc;if(rc==-1)inputNotReady++;else inputOtherFail++;}return rc;}
            catch{inputSendFail++;throw;}
            finally{double cost=InputMs(start,InputNow());inputSendSum+=cost;inputSendMax=Math.Max(inputSendMax,cost);}
        }
        private string InputDiagnostics(){
            string mode=fastInputFailed?"Legacy fallback":inputPump!=null?"Fast requested 4ms":"Legacy requested 8ms";
            long skipped=inputSkipped+(inputPump==null?0:Interlocked.Read(ref inputPump.Coalesced));
            string cadence=inputGapN>0?$"{inputGapSum/inputGapN:F2}/{inputGapMax:F2}ms":"n/a";
            string send=inputSendN>0?$"{inputSendSum/inputSendN:F3}/{inputSendMax:F3}ms":"n/a";
            string dispatch=inputDispatchN>0?$"{inputDispatchSum/inputDispatchN:F2}/{inputDispatchMax:F2}ms":"n/a";
            return $"Input {mode} | polls {inputPollN} | gap avg/max {cadence} | >16/25ms {inputGap16}/{inputGap25}\nPad core call avg/max {send} | ok/fail {inputSendOk}/{inputSendFail} | dispatch {dispatch} | coalesced {skipped} | watchdog {inputFallback}\nPad not-ready {inputNotReady} | other rc {inputOtherFail} | last nonzero {inputLastRc}";
        }
        private bool windowActive=true, chordHeld, neutralSent=true;
        private bool oldView,oldMenu,viewSent,menuSent;
        private long viewAt,menuAt,pendingUntil;
        private uint pendingBit;
        private int chordMode;
        private void ResetChord(){ oldView=oldMenu=viewSent=menuSent=false; pendingUntil=0; chordMode=0; shortcutWaiting=shortcutPsPulse=false; }
        private string inputError="";
        private static int Axis(double v) { return (int)Math.Round(Math.Max(-1,Math.Min(1,v))*32767); }
        private static int Trigger(double v) { return (int)Math.Round(Math.Max(0,Math.Min(1,v))*255); }
        private static bool Has(GamepadButtons b,GamepadButtons f) { return (b&f)==f; }
        private void NeutralPad() {
            if(active && !neutralSent) { try { SendPadMeasured(0,0,0,0,0,0,0); } catch {} }
            neutralSent=true;
        }
        private void PollInput() {
            if(!active || busy || suspended) {inputLast=0;return;}
            try {
                if(!windowActive || videoRoot.Visibility!=Visibility.Visible || Gamepad.Gamepads.Count==0) { inputLast=0; CloseExitMenu(); NeutralPad(); ResetChord(); return; }
                RecordInputPoll();
                var r=Gamepad.Gamepads[0].GetCurrentReading(); var b=r.Buttons;
                bool view=Has(b,GamepadButtons.View), menu=Has(b,GamepadButtons.Menu);
                bool lb=Has(b,GamepadButtons.LeftShoulder), rb=Has(b,GamepadButtons.RightShoulder);
                if(exitOpen){PollExitMenu(r);return;}
                if(exitGuard){NeutralPad();if(MenuNeutral(r)){exitGuard=false;ResetChord();chordHeld=false;}return;}
                // Full chord always wins over the PS chord.
                if(view&&menu&&lb&&rb){OpenExitMenu();return;}
                if(shortcutPsPulse){
                    if(unchecked(Environment.TickCount-shortcutPsAt)<48){SendShortcutPsPulse();return;}
                    shortcutPsPulse=false;NeutralPad();chordHeld=true;return;
                }
                if(chordHeld) { if(!view&&!menu&&!lb&&!rb) chordHeld=false; else { NeutralPad(); ResetChord(); return; } }
                // Delay single View/Menu briefly, so a simultaneous chord does not emit both individual keys.
                long now=Environment.TickCount;
                if(view&&!oldView){viewAt=now; viewSent=false;}
                if(menu&&!oldMenu){menuAt=now; menuSent=false;}
                // Give the four-button chord 160ms to form before committing a shorter shortcut.
                // Normal shoulder-only gameplay and single View/Menu retain the existing path.
                if(chordMode==0 && (shortcutWaiting || (view&&menu))) {
                    if(!shortcutWaiting){shortcutWaiting=true;shortcutAt=Environment.TickCount;}
                    if(view&&menu&&unchecked(Environment.TickCount-shortcutAt)<160){NeutralPad();return;}
                    ResetChord();
                    if(view&&menu){chordMode=1;viewSent=menuSent=true;}
                    else{shortcutPsPulse=true;shortcutPsAt=Environment.TickCount;SendShortcutPsPulse();return;}
                }
                uint p=0;
                bool ps=chordMode==1 && view && menu;
                if(chordMode==1) { if(!view&&!menu) chordMode=0; }
                else {
                    if(view && unchecked((int)(now-viewAt))>=90){p|=1u<<14;viewSent=true;}
                    if(menu && unchecked((int)(now-menuAt))>=90){p|=1u<<12;menuSent=true;}
                    if(!view&&oldView&&!viewSent){pendingBit=1u<<14;pendingUntil=now+48;}
                    if(!menu&&oldMenu&&!menuSent){pendingBit=1u<<12;pendingUntil=now+48;}
                    if(pendingUntil!=0 && unchecked((int)(pendingUntil-now))>0) p|=pendingBit;
                    else pendingUntil=0;
                }
                oldView=view; oldMenu=menu;
                if(Has(b,GamepadButtons.A)) p|=1u<<0;
                if(Has(b,GamepadButtons.B)) p|=1u<<1;
                if(Has(b,GamepadButtons.X)) p|=1u<<2;
                if(Has(b,GamepadButtons.Y)) p|=1u<<3;
                if(Has(b,GamepadButtons.DPadLeft)) p|=1u<<4;
                if(Has(b,GamepadButtons.DPadRight)) p|=1u<<5;
                if(Has(b,GamepadButtons.DPadUp)) p|=1u<<6;
                if(Has(b,GamepadButtons.DPadDown)) p|=1u<<7;
                if(lb) p|=1u<<8;
                if(rb) p|=1u<<9;
                if(Has(b,GamepadButtons.LeftThumbstick)) p|=1u<<10;
                if(Has(b,GamepadButtons.RightThumbstick)) p|=1u<<11;
                if(ps) p|=1u<<15;
                int rc=SendPadMeasured(p,Axis(r.LeftThumbstickX),Axis(-r.LeftThumbstickY),Axis(r.RightThumbstickX),Axis(-r.RightThumbstickY),Trigger(r.LeftTrigger),Trigger(r.RightTrigger));
                neutralSent=false;
                inputError=rc>0?"Pad error: "+rc:"";
            } catch(Exception ex) { inputError=Error(ex); }
        }
        private ComboBox audioMode65;
        private void UpdateAudioControls65(){
            if(audioMode65==null||adaptiveLow==null||audioBufferChoice==null)return;
            bool classic=audioMode65.SelectedIndex==0;
            adaptiveLow.Visibility=audioBufferChoice.Visibility=classic?Visibility.Visible:Visibility.Collapsed;
            adaptiveLow.IsEnabled=audioBufferChoice.IsEnabled=classic&&!busy&&!active;
        }
        private int AdaptiveTarget65(){return adaptiveLow.SelectedIndex==1?5:adaptiveLow.SelectedIndex==2?0:(int)audioBufferChoice.SelectedItem;}
        private Task StartAudio() {
            StopAudio();audioError="";audioState="Opening";
            uint gen=chiaki_uwp_video_generation();
            try{
                int choice=audioMode65.SelectedIndex;
                if(choice<0||choice>3)throw new InvalidOperationException("Invalid audio output mode");
                int rc=chiaki_audio_start_sched(gen,choice==0?AdaptiveTarget65():0,choice==0?1:choice==1?7:choice==2?9:13,choice==0?0:1,0,0);
                if(rc!=0)throw new InvalidOperationException("XAudio2 start HRESULT 0x"+rc.ToString("X8"));
                audioState=choice==3?"LAN v5 Extreme Refined":choice==2?"LAN v5 Balanced":choice==1?"LAN v5 Extreme":"Adaptive PCM Classic";
            }catch(Exception ex){audioError=Error(ex);StopAudio();audioState="Failed";}
            return Task.CompletedTask;
        }
        private void StopAudio() {
            try{chiaki_audio_stop();}catch(Exception ex){audioError=Error(ex);}
            audioState="Stopped";
        }
        private string AudioDiagnostics(bool includeInput=true) {
            string s="Audio: "+audioState;
            if(chiaki_audio_stats(nativeAudioStats,nativeAudioStats.Length)==0){
                long ast=unchecked((long)nativeAudioStats[0]); int aerr=unchecked((int)nativeAudioStats[1]);
                s=$"XAudio2: {(ast==2?"Playing":ast==1?"Buffering":"Failed")} | PCM {(nativeAudioStats[8]==13?"LAN v5 Extreme Refined (10ms startup)":nativeAudioStats[8]==12?"LAN v5 Extreme R2 (10ms startup)":nativeAudioStats[8]==11?"LAN v5 Extreme Guard (10ms startup)":nativeAudioStats[8]==10?"LAN v5 Balanced Ultra (15ms startup)":nativeAudioStats[8]==9?"LAN v5 Balanced (15ms startup)":nativeAudioStats[8]==7?"LAN v5 Extreme (10ms startup)":nativeAudioStats[8]==6?"LAN v5 Turbo (15ms startup)":nativeAudioStats[8]==5?"LAN v5 Direct (25ms startup)":"Adaptive Classic "+AdaptiveTarget65()+"->"+(nativeAudioStats[9]/48.0).ToString("F0")+"ms")} | voice blocks {nativeAudioStats[2]} ({nativeAudioStats[18]/48.0:F0}ms each) | drift {unchecked((long)nativeAudioStats[3])}ppm";
                if(nativeAudioStats[19]>0)s+=$" | submit-to-buffer-start {nativeAudioStats[20]/1000.0/nativeAudioStats[19]:F2}/{nativeAudioStats[21]/1000.0:F2}ms avg/max";
                s+=$"\nAudio underruns {nativeAudioStats[4]} | rebuffers {nativeAudioStats[5]} | trim frames {nativeAudioStats[7]} | code 0x{aerr:X8}";
                s+=$"\nPCM short {nativeAudioStats[10]} | {(nativeAudioStats[8]>=5?"entry empty":"voice empty")} {nativeAudioStats[11]} | padded {nativeAudioStats[12]/48.0:F0}ms";
                if(nativeAudioStats[8]==13)s+=" (concealment)";
                if(nativeAudioStats[8]<5)s+=$" | worker gap max {nativeAudioStats[17]}ms";
                if(nativeAudioStats[8]==1)s+=$" | voice limit {nativeAudioStats[22]} | recovery policy {(nativeAudioStats[23]==1?"5ms / 10s":"10ms / 30s")}";
                if(nativeAudioStats[8]>=4)s+=$" | demand passes {nativeAudioStats[22]} bytes {nativeAudioStats[23]}";
                if(nativeAudioStats[8]!=0)s+=$" | target +{nativeAudioStats[13]}/-{nativeAudioStats[14]} | recovery {nativeAudioStats[15]}ms ({nativeAudioStats[16]} completed)";
            }
            if(videoFeed!=null && chiaki_uwp_pcm_metrics(videoFeed.Generation,audioStats,audioStats.Length)==0) {
                if(nativeAudioStats[8]<5)s+=$" | PCM queue {BitConverter.ToUInt64(audioStats,0)/48.0:F1}ms";
                s+=$" | decoded {BitConverter.ToUInt64(audioStats,8)} | legacy ring drop {BitConverter.ToUInt64(audioStats,16)} | silence {BitConverter.ToUInt64(audioStats,24)} | errors {BitConverter.ToUInt64(audioStats,32)}";
                ulong gaps=BitConverter.ToUInt64(audioStats,48);
                if(gaps>0)s+=$"\nPCM callback gap {BitConverter.ToUInt64(audioStats,56)/1000.0/gaps:F1}/{BitConverter.ToUInt64(audioStats,64)/1000.0:F1}ms avg/max | late max {BitConverter.ToUInt64(audioStats,72)/1000.0:F1}ms >5ms {BitConverter.ToUInt64(audioStats,80)}/{gaps}";
            }
            if(chiaki_audio_sched_stats(audioSchedStats,audioSchedStats.Length)==0){
                var a=audioSchedStats;
                s+=$"\nWorker {a[0]} | QPC gap avg/p95/p99/max {a[1]/1000.0:F2}/{a[2]/1000.0:F2}/{a[3]/1000.0:F2}/{a[4]/1000.0:F2}ms";
                s+=$"\nEnd notice avg/p95/p99/max {a[6]/1000.0:F2}/{a[7]/1000.0:F2}/{a[8]/1000.0:F2}/{a[9]/1000.0:F2}ms n={a[10]}";
                s+=$"\nPCM notice avg/p95/p99/max {a[11]/1000.0:F2}/{a[12]/1000.0:F2}/{a[13]/1000.0:F2}/{a[14]/1000.0:F2}ms n={a[15]}";
                s+=$"\nPCM snapshot/pull max {a[16]/1000.0:F2}/{a[17]/1000.0:F2}ms | waits {a[18]} timeout {a[19]} guard {a[20]} priority err {a[21]}";
            }
            if(chiaki_audio_engine_stats(audioEngineStats,audioEngineStats.Length)==0){
                var l=audioEngineStats;
                s+=$"\nEngine latency estimate {(l[0]>0?(l[0]/48.0).ToString("F2")+"ms":"n/a")} | engine glitches {l[1]} | valid/invalid samples {l[2]}/{l[3]}";
            }
            if(chiaki_audio_lan5_stats(audioLan5Stats,audioLan5Stats.Length)==0)
                s+=$"\nLAN v5 passes {audioLan5Stats[0]} | demand supplied/missed {audioLan5Stats[1]}/{audioLan5Stats[2]} frames | missed passes {audioLan5Stats[6]}";
            if(nativeAudioStats[8]>=5){
                var v=audioLan5Stats;
                s+=$"\nDirect ring {v[3]/48.0:F1}ms | overflow {v[4]/48.0:F1}ms | trim events {v[7]} | measured drift {unchecked((long)v[8])}ppm";
                s+=$"\nPass gap max {v[9]/1000.0:F2}ms | callback max {v[5]}us | >1ms {v[10]}";
                if(nativeAudioStats[8]>=6)s+=$" | rescue blocks {v[11]}";
            }
            if(chiaki_audio_lan3_stats(audioLan3Stats,audioLan3Stats.Length)==0){
                var q=audioLan3Stats;
                s+=$"\nLAN source remain {q[0]/48.0:F1}/{q[6]/48.0:F1}ms | {(nativeAudioStats[8]>=5?"pre-pass PCM+voice":"PCM+voice")} {q[1]/48.0:F1}ms avg/peak {(q[3]>0?q[2]/48.0/q[3]:0):F1}/{q[4]/48.0:F1}ms | cursor fallback {q[5]}";
            }
            if(nativeAudioStats[8]==10&&chiaki_audio_ultra_stats(audioUltraStats,audioUltraStats.Length)==0){
                var u=audioUltraStats;
                s+=$"\nUltra reserve/target/margin {u[0]/48.0:F1}/{u[1]/48.0:F1}/{u[2]/48.0:F1}ms | supply gap max {u[3]/1000.0:F1}ms | risk passes {u[4]}";
                s+=$"\nUltra normal/emergency trims {u[5]}/{u[6]} | short within 2s of trim {u[7]} | last short supply age/margin {u[8]/1000.0:F1}/{u[9]/48.0:F1}ms";
            }
            if((nativeAudioStats[8]==11||nativeAudioStats[8]==12)&&chiaki_audio_guard_stats(guardStats,6)==0&&guardStats[0]>0){
                string trimAge=guardStats[2]==ulong.MaxValue?"none":guardStats[2]+"ms";
                s+=$"\nLast short at {guardStats[1]}ms | since trim {trimAge} | needed/ring {guardStats[3]}/{guardStats[4]} frames | shorts within 2s of trim {guardStats[5]}";
            }
            if(includeInput)s+="\n"+InputHudDiagnostics();
            if(audioError.Length>0) s+="\n"+audioError;
            return s;
        }

        private Grid videoRoot, appRoot;
        private string InputHudDiagnostics(){return "Pad updates: "+chiaki_uwp_pad_count()+" "+inputError+"\n"+InputDiagnostics();}
        private Border videoBar;
        private bool viewWasDown, menuWasDown;
        private ScrollViewer homeView;
        private ComboBox adaptiveLow;
        private ComboBox bitrateMode, bitrateChoice, renderChoice, textureChoice, codecChoice, pacingChoice, audioBufferChoice, effectChoice, sharpChoice;
        private bool hdrModeSet;
        private int activeEffect, activeSharp, activeOpt;
        private ComboBox optChoice, pipelineChoice;
        private Button benchButton,bench12Button,decodeButton,hdrColorButton;
        [DllImport("chiaki_uwp_d3d12_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_hwdecode_test([Out] byte[] data,int capacity);
        private async void DecodeClicked(object sender,RoutedEventArgs e){
            if(active||busy)return;
            busy=true;UpdateButtons();benchText.Text="Running HEVC Main/Main10 D3D11VA and D3D12VA decode tests...";
            try{benchText.Text=await Task.Run(()=>{var data=new byte[8192];int rc=chiaki_hwdecode_test(data,data.Length);if(rc!=0)return "Hardware decode test error: "+rc;int n=Array.IndexOf(data,(byte)0);return Encoding.UTF8.GetString(data,0,n<0?data.Length:n);});}
            catch(Exception ex){benchText.Text="Hardware decode test unavailable: "+Error(ex);}
            finally{busy=false;UpdateButtons();RestoreHomeFocus(sender as Control);}
        }
        [DllImport("chiaki_uwp_d3d12_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_d3d12_benchmark([Out] byte[] data,int capacity);
        private async void Bench12Clicked(object sender,RoutedEventArgs e){
            if(active||busy)return;
            busy=true;UpdateButtons();benchText.Text="Running D3D12 4K offscreen FSR / RCAS benchmark...";
            try{benchText.Text=await Task.Run(()=>{var data=new byte[8192];int rc=chiaki_d3d12_benchmark(data,data.Length);if(rc!=0)return "D3D12 benchmark error: "+rc;int n=Array.IndexOf(data,(byte)0);return Encoding.UTF8.GetString(data,0,n<0?data.Length:n);});}
            catch(Exception ex){benchText.Text="D3D12 benchmark unavailable: "+Error(ex);}
            finally{busy=false;UpdateButtons();RestoreHomeFocus(sender as Control);}
        }
        private TextBlock benchText;
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_benchmark(int effect,[Out] byte[] data,int capacity);
        private async void HdrColorClicked(object sender,RoutedEventArgs e){
            if(active||busy)return;
            busy=true;UpdateButtons();benchText.Text="Running offline HDR color self-test (no PS5 or HDMI mode change)...";
            try{benchText.Text=await Task.Run(()=>{var data=new byte[8192];int rc=chiaki_gpu_benchmark(4,data,data.Length);if(rc!=0)return "HDR color test error: "+rc;int n=Array.IndexOf(data,(byte)0);return Encoding.UTF8.GetString(data,0,n<0?data.Length:n);});}
            catch(Exception ex){benchText.Text="HDR color test unavailable: "+Error(ex);}
            finally{busy=false;UpdateButtons();RestoreHomeFocus(sender as Control);}
        }
        private async void BenchClicked(object sender,RoutedEventArgs e){
            if(active||busy)return;
            int fx=effectChoice.SelectedIndex==3?3:1;
            busy=true;UpdateButtons();benchText.Text="Running 4K offscreen FSR benchmark ("+(fx==3?"CAS":"RCAS")+" 0.5)...";
            try{benchText.Text=await Task.Run(()=>{var data=new byte[8192];int rc=chiaki_gpu_benchmark(fx,data,data.Length);if(rc!=0)return "Benchmark error: "+rc;int n=Array.IndexOf(data,(byte)0);return Encoding.UTF8.GetString(data,0,n<0?data.Length:n);});}
            catch(Exception ex){benchText.Text="Benchmark unavailable: "+Error(ex);}
            finally{busy=false;UpdateButtons();RestoreHomeFocus(sender as Control);}
        }
        private Button probeButton;
        private TextBlock probeText;
        [DllImport("chiaki_uwp_d3d12_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_d3d12_probe([Out] byte[] data,int capacity);
        private async void ProbeClicked(object sender,RoutedEventArgs e){
            if(active||busy)return;
            busy=true;UpdateButtons();probeText.Text="Querying D3D12 hardware capabilities...";
            try{probeText.Text=await Task.Run(()=>{var data=new byte[8192];int rc=chiaki_d3d12_probe(data,data.Length);if(rc!=0)return "Probe error: "+rc;int n=Array.IndexOf(data,(byte)0);return Encoding.UTF8.GetString(data,0,n<0?data.Length:n);});}
            catch(Exception ex){probeText.Text="D3D12 probe unavailable: "+Error(ex);}
            finally{busy=false;UpdateButtons();RestoreHomeFocus(sender as Control);}
        }
        private string hdrStatus="SDR";
        private int requestedCodec;
        private Button refreshVideo, resetVideo;
        private StackPanel pairingPanel;
        private TextBlock outputInfo, bitrateInfo;
        private Grid startupCover;
        private int requestedMbps=200;
        private bool requestedFixed, requestedHint;
        private ComboBox experiment78;
        private string SessionNote78(){
            if(chiaki_uwp_network_stats(netStats,netStats.Length)!=0) return "";
            switch(netStats[34]){
                case 1:return "V20 negotiation interrupted.";
                case 3:return "V20 negotiation timed out. Select V12 and reconnect.";
                case 4:return "PS5 selected V12. Select V12 and reconnect.";
                case 5:return "No supported V20 response. Select V12 and reconnect.";
                case 6:return "V20 initialization failed. Select V12 and reconnect.";
                case 7:return "Version request failed. Select V12 and reconnect.";
            }
            if(netStats[32]>1)return "STREAMINFOACK failed (status "+netStats[32]+").";
            if(netStats[34]==2 && netStats[32]==0)return "V20 selected but startup did not complete. Select V12 and reconnect.";
            return "";
        }
        private bool requestedMinBandwidth;
        private bool rxWindowStarted;
        private double peakRate;
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_network_stats([Out] ulong[] data,int count);
        private readonly ulong[] netStats=new ulong[36];
        private bool netStatsOk;
        private readonly System.Collections.Generic.List<System.Collections.Generic.KeyValuePair<double,ulong>> netWindow=new System.Collections.Generic.List<System.Collections.Generic.KeyValuePair<double,ulong>>();
        private double tenRate=-1, sixtyRate=-1;
        private static string NetLoss(ulong received,ulong lost,ulong windows){
            double total=(double)received+lost;return windows==0||total<=0?"n/a":(100.0*lost/total).ToString("F3")+"% ("+lost+"/"+total.ToString("F0")+")";
        }
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_traffic_stats([Out] ulong[] data,int count);
        private readonly ulong[] traffic=new ulong[12];
        private readonly ulong[] trafficPrevious=new ulong[12];
        private readonly double[] trafficRate=new double[12];
        private bool trafficValid,trafficSample;
        private double udpPeak;
        private readonly System.Collections.Generic.List<System.Collections.Generic.KeyValuePair<ulong,ulong>> udpWindow=new System.Collections.Generic.List<System.Collections.Generic.KeyValuePair<ulong,ulong>>();
        private double udpTen=-1;
        private void ResetTraffic(){
            Array.Clear(traffic,0,traffic.Length);Array.Clear(trafficPrevious,0,trafficPrevious.Length);
            Array.Clear(trafficRate,0,trafficRate.Length);trafficValid=trafficSample=false;udpPeak=0;udpTen=-1;udpWindow.Clear();
        }
        private void PollTraffic(){
            trafficValid=chiaki_uwp_traffic_stats(traffic,traffic.Length)==0;
            if(!trafficValid||traffic[1]==0)return;
            if(trafficPrevious[1]>0&&traffic[1]>trafficPrevious[1]){
                double seconds=(traffic[1]-trafficPrevious[1])/1000.0;
                if(seconds>=0.5){
                    bool monotonic=true;for(int i=2;i<traffic.Length;i++)if(traffic[i]<trafficPrevious[i])monotonic=false;
                    if(monotonic){for(int i=2;i<traffic.Length;i++)trafficRate[i]=(traffic[i]-trafficPrevious[i])*8.0/seconds/1000000.0;
                        trafficSample=true;udpPeak=Math.Max(udpPeak,trafficRate[2]);}
                    else{trafficSample=false;udpPeak=0;udpTen=-1;udpWindow.Clear();}
                }else return;
            }
            Array.Copy(traffic,trafficPrevious,traffic.Length);
            udpWindow.Add(new System.Collections.Generic.KeyValuePair<ulong,ulong>(traffic[1],traffic[2]));
            while(udpWindow.Count>1&&udpWindow[1].Key+10000<=traffic[1])udpWindow.RemoveAt(0);
            var oldest=udpWindow[0];ulong span=traffic[1]-oldest.Key;
            udpTen=span>=9500&&traffic[2]>=oldest.Value?(traffic[2]-oldest.Value)*8.0/(span/1000.0)/1000000.0:-1;
        }
        private string TrafficRate(int index,ulong flag){
            if(!trafficValid||(traffic[0]&flag)==0)return "n/a";
            if(!trafficSample)return "warming";
            if((flag==1&&traffic[3]==0)||(flag==2&&traffic[7]+traffic[8]+traffic[9]==0)||(flag==4&&traffic[11]==0))return "no samples";
            return trafficRate[index].ToString("F2");
        }
        private string TrafficDiagnostics(){
            if(!trafficValid)return "Transport RX: n/a";
            bool udp=(traffic[0]&1)!=0&&traffic[3]>0, video=(traffic[0]&2)!=0;
            string avg=udp&&traffic[1]>=1000?(traffic[2]*8.0/(traffic[1]/1000.0)/1000000.0).ToString("F2"):"n/a";
            string peak=udp&&trafficSample?udpPeak.ToString("F2"):"n/a";
            string ten=udp&&udpTen>=0?udpTen.ToString("F2"):"n/a";
            double total=(double)traffic[4]+traffic[5];
            string fec=video&&total>0?(100.0*traffic[5]/total).ToString("F1")+"%":"n/a";
            string count=udp?traffic[3].ToString():"n/a";
            // A remainder between observation layers, not exact wire overhead.
            double measured=(double)traffic[4]+traffic[5]+traffic[6]+traffic[10];
            string residual=(traffic[0]&7)==7&&udp&&traffic[7]+traffic[8]>0&&traffic[11]>0&&traffic[1]>=1000&&measured<=traffic[2]?
                ((traffic[2]-measured)*8.0/(traffic[1]/1000.0)/1000000.0).ToString("F2"):"n/a";
            return $"Takion socket RX {TrafficRate(2,1)} | avg {avg} | 10s {ten} | peak {peak} Mbps | datagrams {count}\nVideo unit source {TrafficRate(4,2)} | FEC {TrafficRate(5,2)} Mbps ({fec} bytes) | audio receiver {TrafficRate(10,4)} Mbps\nUnattributed avg {residual} Mbps (not exact overhead) | invalid units {(video?traffic[9].ToString():"n/a")} | hook mask {traffic[0]} (UDP 1 / video 2 / audio 4)";
        }

        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_qp_arm();
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern void chiaki_uwp_qp_discard();
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_qp_stats([Out] ulong[] data,int count);
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_qp_copy([Out] byte[] data,int size);
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_qp_request();
        private CheckBox qpCapture;
        private bool qpRequestAttempted;
        private TextBlock qpStatus;
        private bool qpArmed;
        private readonly ulong[] qpStats=new ulong[4];
        private string QpDiagnostics(){
            if(!qpArmed)return "HEVC capture: off";
            if(chiaki_uwp_qp_stats(qpStats,4)!=0)return "HEVC capture: n/a";
            string[] names={"off","waiting for random access after 15s","recording","complete","size limit","discontinuity","no keyframe","stopped early"};
            return $"HEVC capture {(qpStats[0]<8?names[(int)qpStats[0]]:"unknown")} | {qpStats[2]} samples | {qpStats[1]/1048576.0:F2} MiB | IDR attempt {(qpRequestAttempted?"yes":"no")}";
        }
        private void BuildQpCapture(StackPanel panel){
            qpCapture=new CheckBox{Content="Capture HEVC sample on next connection (one shot)",IsChecked=false};
            qpStatus=Text("Off. Opt-in only: saves up to 5s / 32 MiB of gameplay video to local qp-captures after disconnect. No audio or credentials. Starts at usable random access after 15s. One IDR request may be sent; wait up to 45s.",14,true);
            panel.Children.Add(qpCapture);panel.Children.Add(qpStatus);
        }
        private void PrepareQpCapture(){
            chiaki_uwp_qp_discard();qpArmed=false;qpRequestAttempted=false;
            if(qpCapture.IsChecked!=true)return;
            qpCapture.IsChecked=false;
            if(requestedCodec==0){qpStatus.Text="Capture skipped: HEVC only.";return;}
            qpArmed=chiaki_uwp_qp_arm()==0;
            qpStatus.Text=qpArmed?"Capture armed for this session.":"Capture allocation failed; streaming continues normally.";
        }
        private async Task<string> SaveQpCaptureAsync(){
            if(!qpArmed)return "";
            try{
                if(suspended)return " Capture discarded on suspend.";
                if(chiaki_uwp_qp_stats(qpStats,4)!=0||(qpStats[0]!=3&&qpStats[0]!=4)||qpStats[2]<30||qpStats[1]==0||qpStats[1]>64UL*1024*1024){qpStatus.Text="No complete sample collected (state "+qpStats[0]+", IDR attempted "+qpRequestAttempted+").";return " No HEVC capture collected.";}
                var data=new byte[(int)qpStats[1]];
                if(chiaki_uwp_qp_copy(data,data.Length)!=data.Length)throw new InvalidOperationException("Capture read failed");
                var folder=await ApplicationData.Current.LocalFolder.CreateFolderAsync("qp-captures",CreationCollisionOption.OpenIfExists);
                string name="qp-"+DateTime.UtcNow.ToString("yyyyMMdd-HHmmss",CultureInfo.InvariantCulture)+"-"+requestedMbps+"m-"+(requestedFixed?"fixed":"adaptive")+"-"+(requestedHint?"hint":"nohint")+"-"+(requestedCodec==2?"hdr":"sdr")+(requestedMinBandwidth?"-minbw50000":"-minbw0")+".hevc";
                var file=await folder.CreateFileAsync(name,CreationCollisionOption.GenerateUniqueName);
                await FileIO.WriteBytesAsync(file,data);
                qpStatus.Text="Saved LocalState/qp-captures/"+file.Name+" | "+qpStats[2]+" samples. Delete captures after analysis.";
                return " HEVC sample saved: "+file.Name;
            }catch(Exception ex){qpStatus.Text="Capture save failed: "+Error(ex);return " Capture save failed.";}
            finally{chiaki_uwp_qp_discard();qpArmed=false;}
        }

        private string NetDiagnostics(){
            string actual=$"Video RX recent {rate:F2} Mbps | 10s {(tenRate<0?"warming":tenRate.ToString("F2")+" Mbps")} | 60s {(sixtyRate<0?"warming":sixtyRate.ToString("F2")+" Mbps")}";
            if(!netStatsOk)return actual+" | PS5 quality unavailable";
            string quality=netStats[33]==0?"PS5 target pending":netStats[33]==2?"PS5 target missing":
                netStats[14]>5000?"PS5 target stale":$"PS5 target {netStats[2]/1000000.0:F2} Mbps (raw {netStats[2]}) | age {netStats[14]/1000.0:F1}s";
            string rtt=netStats[5]==0?"n/a":(netStats[6]/1000.0).ToString("F2");
            string ackState=netStats[32]==0?"pending":netStats[32]==1?"sent":netStats[32]==2?"encode failed":netStats[32]==3?"send failed":"invalid";
            string ackValue=netStats[32]==0?"...":netStats[30]==0?"legacy":(netStats[30]/1000.0).ToString("F1")+" Mbps";
            string transport=netStats[20]==0?"Transport: waiting":"Socket RX "+(netStats[21]==0?"n/a":(netStats[21]/1024.0).ToString("F0")+" KiB")+" | wire window "+(netStats[22]/1024.0).ToString("F0")+" KiB";
            string probe=netStats[23]==0?"Launch probe: waiting":$"Launch MTU {netStats[24]}/{netStats[25]} | RTT {netStats[26]/1000.0:F3} ms";
            string testName=netStats[35]==1?"ACK":netStats[35]==3?"ACK":"?";
            return $"{testName} | V{netStats[28]} | Setting {netStats[0]/1000.0:F1} | Launch {netStats[29]/1000.0:F1} Mbps | ACK {ackValue} {ackState} ({netStats[31]} B)\n{quality} | RTT field {rtt}\n{actual}\n{transport} | {probe}\nLoss pre-cap {NetLoss(netStats[8],netStats[9],netStats[7])} n={netStats[7]} | report log {NetLoss(netStats[11],netStats[12],netStats[10])} n={netStats[10]}";
        }
        private uint hdmiW, hdmiH;
        private double hdmiHz, panelW, panelH, panelSX, panelSY;
        private string hdmiText="HDMI: unavailable";
        private async Task EnableHdrMode() {
            var info=Windows.Graphics.Display.Core.HdmiDisplayInformation.GetForCurrentView();
            var current=info.GetCurrentDisplayMode();
            Windows.Graphics.Display.Core.HdmiDisplayMode best=null;
            double bestScore=-1;
            foreach(var m in info.GetSupportedDisplayModes()){
                if(!m.IsSmpte2084Supported || m.RefreshRate<59 || m.RefreshRate>61)continue;
                if(m.ResolutionWidthInRawPixels!=current.ResolutionWidthInRawPixels || m.ResolutionHeightInRawPixels!=current.ResolutionHeightInRawPixels)continue;
                double score=m.BitsPerPixel*100-Math.Abs(m.RefreshRate-current.RefreshRate);
                if(score>bestScore){best=m;bestScore=score;}
            }
            if(best==null)throw new InvalidOperationException("No HDR10 60Hz HDMI mode matching current resolution. Enable HDR10 on Xbox/display.");
            hdrModeSet=true; // restore even if the request partially succeeds
            if(!await info.RequestSetCurrentDisplayModeAsync(best,Windows.Graphics.Display.Core.HdmiDisplayHdrOption.Eotf2084))throw new InvalidOperationException("Xbox rejected HDR10 HDMI mode.");
            hdrStatus="HDR10 HDMI request accepted";ReadHdmi();
        }
        private async Task RestoreHdrMode() {
            if(!hdrModeSet)return;
            try {await Windows.Graphics.Display.Core.HdmiDisplayInformation.GetForCurrentView().SetDefaultDisplayModeAsync();hdrModeSet=false;hdrStatus="SDR";ReadHdmi();}
            catch(Exception ex){hdrStatus="HDR restore failed: "+Error(ex);}
        }
        private string CodecLabel(){return requestedCodec==2?"HEVC HDR10":requestedCodec==1?"HEVC SDR":"H.264";}
        private void ReadHdmi() {
            hdmiW=hdmiH=0; hdmiHz=0; hdmiText="HDMI: unavailable";
            try {
                var info=Windows.Graphics.Display.Core.HdmiDisplayInformation.GetForCurrentView();
                var mode=info.GetCurrentDisplayMode();
                hdmiW=mode.ResolutionWidthInRawPixels; hdmiH=mode.ResolutionHeightInRawPixels; hdmiHz=mode.RefreshRate;
                hdmiText=$"HDMI {hdmiW}x{hdmiH} @ {hdmiHz:F2}Hz";
                if(checkedWidth77!=hdmiW||checkedHeight77!=hdmiH){
                    checkedWidth77=hdmiW;checkedHeight77=hdmiH;
                    bool any=false,hdr120=false;
                    hdmiModes77="120Hz unknown";
                    foreach(var candidate in info.GetSupportedDisplayModes()){
                        if(candidate.ResolutionWidthInRawPixels!=hdmiW||candidate.ResolutionHeightInRawPixels!=hdmiH||candidate.RefreshRate<119||candidate.RefreshRate>121)continue;
                        any=true;hdr120|=candidate.IsSmpte2084Supported;
                    }
                    hdmiModes77=any?(hdr120?"120Hz + HDR listed":"120Hz listed"):"120Hz not listed";
                }
            } catch { }
            if(outputInfo!=null) outputInfo.Text=hdmiText+" | Render size applies at next connection";
        }
        private uint RenderWidth() {
            if(renderChoice.SelectedIndex==2) return 2560;
            if(renderChoice.SelectedIndex==0) {
                if(hdmiW>=3840 && hdmiH>=2160) return 3840;
                if(hdmiW>=2560 && hdmiH>=1440) return 2560;
            }
            return 1920;
        }
        private int SelectedMbps() { return (int)bitrateChoice.SelectedItem; }
        private void SaveQuality() {
            if(bitrateMode.SelectedIndex<0 || bitrateChoice.SelectedIndex<0 || renderChoice.SelectedIndex<0 || textureChoice.SelectedIndex<0 || codecChoice.SelectedIndex<0 || pacingChoice.SelectedIndex<0 || audioBufferChoice.SelectedIndex<0 || effectChoice.SelectedIndex<0 || sharpChoice.SelectedIndex<0) return;
            var values=ApplicationData.Current.LocalSettings.Values;
            values["experiment-v79"]=experiment78.SelectedIndex; values["quality-mode-v1"]=bitrateMode.SelectedIndex; values["quality-mbps-v1"]=(int)bitrateChoice.SelectedItem; values["quality-render-v1"]=renderChoice.SelectedIndex; values["quality-texture-v2"]=textureChoice.SelectedIndex; values["quality-codec-v2"]=codecChoice.SelectedIndex; values["pace-ab-v1"]=pacingChoice.SelectedIndex; values["quality-audio-ms-v1"]=(int)audioBufferChoice.SelectedItem; values["quality-effect-v1"]=effectChoice.SelectedIndex; values["quality-sharp-v1"]=sharpChoice.SelectedIndex;
            values["quality-fsr-opt-v1"]=optChoice.SelectedIndex;
            values["quality-fsr-pipeline-v1"]=pipelineChoice.SelectedIndex;
            effectChoice.IsEnabled=!active && !busy;sharpChoice.IsEnabled=effectChoice.IsEnabled && effectChoice.SelectedIndex!=0;
            bitrateChoice.IsEnabled=!active && !busy;
            experiment78.IsEnabled=bitrateChoice.IsEnabled;
            int mbps=SelectedMbps();
            bitrateInfo.Text="Launch 100 Mbps | ACK "+mbps+" Mbps | Video rate varies. V20 requires confirmation by PS5.";
        }
        private void BuildQuality(StackPanel panel) {
            var values=ApplicationData.Current.LocalSettings.Values;
            int mode=0, mbps=200, render=0;
            if(values.ContainsKey("quality-mode-v1") && values["quality-mode-v1"] is int) mode=(int)values["quality-mode-v1"];
            if(values.ContainsKey("quality-mbps-v1") && values["quality-mbps-v1"] is int) mbps=(int)values["quality-mbps-v1"];
            if(values.ContainsKey("quality-render-v1") && values["quality-render-v1"] is int) render=(int)values["quality-render-v1"];
            var line=new StackPanel {Orientation=Orientation.Horizontal};
            bitrateMode=new ComboBox {Header="Bitrate mode",MinWidth=180,Margin=new Thickness(0,0,12,0)};
            bitrateMode.Items.Add("Manual target / adaptive");bitrateMode.Items.Add("Fixed target (experimental)");
            bitrateMode.SelectedIndex=mode==1?1:0;
            bitrateChoice=new ComboBox {Header="Target Mbps",MinWidth=120,Margin=new Thickness(0,0,12,0)};
            foreach(int rate in new[]{100,150,200,250}) bitrateChoice.Items.Add(rate);
            bitrateChoice.SelectedIndex=mbps>=100&&mbps<=250&&mbps%50==0?(mbps-100)/50:2;
            renderChoice=new ComboBox {Header="Render size",MinWidth=180};
            renderChoice.Items.Add("Match HDMI (up to 4K)");renderChoice.Items.Add("1920 x 1080");renderChoice.Items.Add("2560 x 1440 (FSR low GPU load)");renderChoice.SelectedIndex=render>=0&&render<=2?render:0;
            line.Children.Add(bitrateMode);line.Children.Add(bitrateChoice);line.Children.Add(renderChoice);panel.Children.Add(line);
            experiment78=new ComboBox{Header="Streaming protocol (reconnect to apply)",MinWidth=430};
            experiment78.Items.Add("V12 / Bandwidth ACK");
            experiment78.Items.Add("V20 / Bandwidth ACK");
            int savedExperiment78=values.ContainsKey("experiment-v79") && values["experiment-v79"] is int ? (int)values["experiment-v79"] : 0;
            experiment78.SelectedIndex=savedExperiment78==1?1:0;
            panel.Children.Add(experiment78);
            textureChoice=new ComboBox {Header="GPU surface mode",MinWidth=230};
            textureChoice.Items.Add("GPU Copy (compatibility)");textureChoice.Items.Add("Zero Copy (direct)");
            textureChoice.SelectedIndex=values.ContainsKey("quality-texture-v2") && values["quality-texture-v2"] is int && (int)values["quality-texture-v2"]==0?0:1;
            var codecLine=new StackPanel {Orientation=Orientation.Horizontal};
            codecLine.Children.Add(textureChoice);
            codecChoice=new ComboBox {Header="Video codec",MinWidth=180,Margin=new Thickness(12,0,0,0)};
            codecChoice.Items.Add("H.264");codecChoice.Items.Add("HEVC SDR");codecChoice.Items.Add("HEVC HDR10 (experimental)");
            codecChoice.SelectedIndex=values.ContainsKey("quality-codec-v2") && values["quality-codec-v2"] is int && (int)values["quality-codec-v2"]>=0 && (int)values["quality-codec-v2"]<=2?(int)values["quality-codec-v2"]:1;
            codecLine.Children.Add(codecChoice);panel.Children.Add(codecLine);
            var latencyLine=new StackPanel {Orientation=Orientation.Horizontal};
            pacingChoice=new ComboBox {Header="Frame pacing",MinWidth=230};pacingChoice.Items.Add("Immediate (latency 1, baseline)");pacingChoice.Items.Add("Display locked (FIFO)");pacingChoice.Items.Add("Immediate L2");pacingChoice.Items.Add("Early EASU / late slot (RCAS)");
            pacingChoice.Items.Add("Immediate L2+");
            pacingChoice.Items.Add("Early EASU+ / Late Slot");
            int savedPace18=values.ContainsKey("pace-ab-v1") && values["pace-ab-v1"] is int ? (int)values["pace-ab-v1"] : 4;
            pacingChoice.SelectedIndex=savedPace18>=0&&savedPace18<6?savedPace18:4;
            audioBufferChoice=new ComboBox {Header="PCM target (ms)",MinWidth=180,Margin=new Thickness(12,0,0,0)};
            for(int i=10;i<=100;i+=10)audioBufferChoice.Items.Add(i);
            int audioMs=values.ContainsKey("quality-audio-ms-v1") && values["quality-audio-ms-v1"] is int?(int)values["quality-audio-ms-v1"]:30;
            audioBufferChoice.SelectedIndex=audioMs>=10 && audioMs<=100 && audioMs%10==0?audioMs/10-1:2;
            latencyLine.Children.Add(pacingChoice);latencyLine.Children.Add(audioBufferChoice);panel.Children.Add(latencyLine);
            audioMode65=new ComboBox{Header="Audio output mode (reconnect)",MinWidth=230};
            foreach(string label in new[]{"Adaptive PCM Classic","LAN v5 Direct Extreme","LAN v5 Direct Balanced","LAN v5 Extreme Refined"})audioMode65.Items.Add(label);
            int savedMode=values.ContainsKey("audio-mode-v65")&&values["audio-mode-v65"] is int?(int)values["audio-mode-v65"]:-1;
            bool oldLan=values.ContainsKey("lan-audio-v1")&&values["lan-audio-v1"] is bool&&(bool)values["lan-audio-v1"];
            bool oldAdaptive=values.ContainsKey("adaptive-audio-v1")&&values["adaptive-audio-v1"] is bool&&(bool)values["adaptive-audio-v1"];
            bool oldWasapi=values.ContainsKey("native-wasapi-v60")&&values["native-wasapi-v60"] is bool&&(bool)values["native-wasapi-v60"];
            int saved67=values.ContainsKey("audio-mode-v67")&&values["audio-mode-v67"] is int?(int)values["audio-mode-v67"]:-1;
            int saved68=values.ContainsKey("audio-mode-v68")&&values["audio-mode-v68"] is int?(int)values["audio-mode-v68"]:-1;
            int saved69=values.ContainsKey("audio-mode-v69")&&values["audio-mode-v69"] is int?(int)values["audio-mode-v69"]:-1;
            int oldChoice=saved68>=0&&saved68<6?saved68:saved67>=0&&saved67<5?saved67:-1;
            int saved70=values.ContainsKey("audio-mode-v70")&&values["audio-mode-v70"] is int?(int)values["audio-mode-v70"]:-1;
            int saved71=values.ContainsKey("audio-mode-v71")&&values["audio-mode-v71"] is int?(int)values["audio-mode-v71"]:-1;
            int saved72=values.ContainsKey("audio-mode-v72")&&values["audio-mode-v72"] is int?(int)values["audio-mode-v72"]:-1;
            int saved73=values.ContainsKey("audio-mode-v73")&&values["audio-mode-v73"] is int?(int)values["audio-mode-v73"]:-1;
            int legacyChoice=saved73>=0&&saved73<8?saved73:saved72>=0&&saved72<7?saved72:saved71>=0&&saved71<6?saved71:saved70>=0&&saved70<5?saved70:saved69>=0&&saved69<4?saved69:oldChoice>=0?(oldChoice==0?0:oldChoice>=2&&oldChoice<=4?oldChoice-1:3):savedMode==0?0:savedMode==2?1:savedMode==1||savedMode==3?3:oldAdaptive&&!oldLan&&!oldWasapi?0:3;
            int saved75=values.ContainsKey("audio-mode-v75")&&values["audio-mode-v75"] is int?(int)values["audio-mode-v75"]:-1;
            // Classic -> Classic, Extreme/retired Guard/R2 -> original Extreme,
            // Stable/Turbo/Balanced/Ultra -> Balanced. Refined always explicit.
            audioMode65.SelectedIndex=saved75>=0&&saved75<4?saved75:legacyChoice==0?0:legacyChoice==3||legacyChoice==6||legacyChoice==7?1:2;
            adaptiveLow=new ComboBox{Header="Classic PCM override (reconnect)",MinWidth=230};
            foreach(string item in new[]{"Use PCM target","5ms","0ms"})adaptiveLow.Items.Add(item);
            int low=values.ContainsKey("adaptive-low-v60")&&values["adaptive-low-v60"] is int?(int)values["adaptive-low-v60"]:0;
            adaptiveLow.SelectedIndex=low>=0&&low<3?low:0;
            adaptiveLow.SelectionChanged+=(_,__)=>{if(adaptiveLow.SelectedIndex>=0)values["adaptive-low-v60"]=adaptiveLow.SelectedIndex;};
            audioMode65.SelectionChanged+=(_,__)=>{if(audioMode65.SelectedIndex>=0)values["audio-mode-v75"]=audioMode65.SelectedIndex;UpdateAudioControls65();};
            panel.Children.Add(audioMode65);panel.Children.Add(adaptiveLow);UpdateAudioControls65();
            fastInput=new CheckBox{Content="Fast input scheduler (4ms requested, experimental)",IsChecked=values.ContainsKey("fast-input-v1")&&values["fast-input-v1"] is bool&&(bool)values["fast-input-v1"]};
            fastInput.Checked+=(_,__)=>values["fast-input-v1"]=true;
            fastInput.Unchecked+=(_,__)=>values["fast-input-v1"]=false;
            panel.Children.Add(fastInput);
            fastHaptics=new CheckBox{Content="Fast haptics via 4ms input scheduler (experimental)",IsChecked=values.ContainsKey("fast-haptics-v1")&&values["fast-haptics-v1"] is bool&&(bool)values["fast-haptics-v1"]};
            fastHaptics.Checked+=(_,__)=>values["fast-haptics-v1"]=true;
            fastHaptics.Unchecked+=(_,__)=>values["fast-haptics-v1"]=false;
            panel.Children.Add(fastHaptics);
            videoWake=new CheckBox{Content="Event-driven video dequeue (experimental)",IsChecked=values.ContainsKey("video-wake-v1")&&values["video-wake-v1"] is bool&&(bool)values["video-wake-v1"]};
            videoWake.Checked+=(_,__)=>values["video-wake-v1"]=true;
            videoWake.Unchecked+=(_,__)=>values["video-wake-v1"]=false;
            panel.Children.Add(videoWake);
            labVideo77=LabOption77("Video Fast Path (includes event wake)","lab-video-v77");
            labNet77=LabOption77("Network Fast Path (PS5 stream)","lab-network-v77");
            labBudget77=new ComboBox{Header="Video Reorder Budget",MinWidth=240};
            labBudget77.Items.Add("Original (16 ms)");labBudget77.Items.Add("Fast (4 ms)");labBudget77.Items.Add("Extreme (2 ms)");
            int budget77=values.ContainsKey("lab-budget-v77")&&values["lab-budget-v77"] is int?(int)values["lab-budget-v77"]:0;
            labBudget77.SelectedIndex=budget77>=0&&budget77<=2?budget77:0;
            labBudget77.SelectionChanged+=(_,__)=>{if(labBudget77.SelectedIndex>=0)values["lab-budget-v77"]=labBudget77.SelectedIndex;};
            panel.Children.Add(labVideo77);panel.Children.Add(labNet77);panel.Children.Add(labBudget77);
            reuseGpu=new CheckBox{Content="D3D11 reuse (forced for L2, L2+ and Early+)",IsChecked=!values.ContainsKey("gpu-reuse-v1")||(values["gpu-reuse-v1"] is bool&&(bool)values["gpu-reuse-v1"])};
            reuseGpu.Checked+=(_,__)=>values["gpu-reuse-v1"]=true;
            reuseGpu.Unchecked+=(_,__)=>values["gpu-reuse-v1"]=false;
            panel.Children.Add(reuseGpu);
            presentationProbe=new CheckBox{Content="DXGI presentation diagnostics (HUD only)",IsChecked=values.ContainsKey("presentation-probe-v1")&&values["presentation-probe-v1"] is bool&&(bool)values["presentation-probe-v1"]};
            presentationProbe.Checked+=(_,__)=>values["presentation-probe-v1"]=true;
            presentationProbe.Unchecked+=(_,__)=>values["presentation-probe-v1"]=false;
            panel.Children.Add(presentationProbe);
            var fxLine=new StackPanel {Orientation=Orientation.Horizontal};
            effectChoice=new ComboBox {Header="SDR / HDR enhancement",MinWidth=240};
            effectChoice.Items.Add("Off (bilinear)");effectChoice.Items.Add("FSR 1.0 (EASU + RCAS)");effectChoice.Items.Add("AMD CAS (sharpen only)");effectChoice.Items.Add("FSR EASU + AMD CAS");
            int fx=values.ContainsKey("quality-effect-v1") && values["quality-effect-v1"] is int?(int)values["quality-effect-v1"]:1;
            effectChoice.SelectedIndex=fx>=0&&fx<=3?fx:0;
            sharpChoice=new ComboBox {Header="Sharpness",MinWidth=130,Margin=new Thickness(12,0,0,0)};
            for(int i=0;i<=10;i++)sharpChoice.Items.Add((i/10.0).ToString("F1",System.Globalization.CultureInfo.InvariantCulture));
            int strength=values.ContainsKey("quality-sharp-v1") && values["quality-sharp-v1"] is int?(int)values["quality-sharp-v1"]:10;
            sharpChoice.SelectedIndex=strength>=0&&strength<=10?strength:3;
            fxLine.Children.Add(effectChoice);fxLine.Children.Add(sharpChoice);panel.Children.Add(fxLine);
            optChoice=new ComboBox {Header="FSR optimization (experimental)",MinWidth=320};
            optChoice.Items.Add("Reference FP32 / RGBA16F");optChoice.Items.Add("Min16 EASU / RCAS");optChoice.Items.Add("RGB10A2 scaled texture");optChoice.Items.Add("Min16 + RGB10A2");
            int opt=values.ContainsKey("quality-fsr-opt-v1") && values["quality-fsr-opt-v1"] is int?(int)values["quality-fsr-opt-v1"]:0;
            optChoice.SelectedIndex=opt>=0&&opt<=3?opt:0;panel.Children.Add(optChoice);
            pipelineChoice=new ComboBox {Header="FSR pipeline (experimental)",MinWidth=320};
            pipelineChoice.Items.Add("Pixel shader / exact PQ math");pipelineChoice.Items.Add("Compute EASU / exact PQ math");pipelineChoice.Items.Add("Pixel shader / PQ LUT");pipelineChoice.Items.Add("A / Compute EASU / PQ LUT");pipelineChoice.Items.Add("Fixed 2x EASU 64 / PQ LUT (test)");pipelineChoice.Items.Add("Fixed 2x EASU 256 / PQ LUT (test)");pipelineChoice.Items.Add("Shared tile EASU / PQ LUT (test)");pipelineChoice.Items.Add("Compute EASU / fast PQ output (test)");pipelineChoice.Items.Add("Shared tile EASU / fast PQ output (test)");
            pipelineChoice.Items.Add("F / SDR RGB FP32 2x");pipelineChoice.Items.Add("K / SDR Luma + Sep Lanczos3");pipelineChoice.Items.Add("M / SDR Luma + HW Bilinear");
            int pipe=values.ContainsKey("quality-fsr-pipeline-v1")&&values["quality-fsr-pipeline-v1"] is int?(int)values["quality-fsr-pipeline-v1"]:9;
            pipelineChoice.SelectedIndex=pipe>=12&&pipe<=14?9:pipe>=0&&pipe<=11?pipe:3;panel.Children.Add(pipelineChoice);
            optChoice.SelectionChanged+=(_,__)=>SaveQuality();pipelineChoice.SelectionChanged+=(_,__)=>SaveQuality();
            probeButton=new Button {Content="Run D3D12 capability probe",FontSize=18};probeButton.Click+=ProbeClicked;panel.Children.Add(probeButton);
            probeText=Text("D3D12 not tested (streaming remains D3D11)",15,true);panel.Children.Add(probeText);
            benchButton=new Button {Content="Run 4K FSR benchmark (no PS5)",FontSize=18};benchButton.Click+=BenchClicked;panel.Children.Add(benchButton);
            bench12Button=new Button {Content="Run D3D12 4K FSR benchmark (no PS5)",FontSize=18};bench12Button.Click+=Bench12Clicked;panel.Children.Add(bench12Button);
            decodeButton=new Button {Content="Run HEVC hardware decode test (no PS5)",FontSize=18};decodeButton.Click+=DecodeClicked;panel.Children.Add(decodeButton);
            hdrColorButton=new Button {Content="Run HDR color self-test (no PS5)",FontSize=18};hdrColorButton.Click+=HdrColorClicked;panel.Children.Add(hdrColorButton);
            benchText=Text("Offscreen benchmark not run",15,true);panel.Children.Add(benchText);
            bitrateInfo=Text("",16,true);panel.Children.Add(bitrateInfo);
            outputInfo=Text("",16,true);panel.Children.Add(outputInfo);
            bitrateMode.SelectionChanged+=(_,__)=>SaveQuality();bitrateChoice.SelectionChanged+=(_,__)=>SaveQuality();renderChoice.SelectionChanged+=(_,__)=>SaveQuality();textureChoice.SelectionChanged+=(_,__)=>SaveQuality();codecChoice.SelectionChanged+=(_,__)=>SaveQuality();pacingChoice.SelectionChanged+=(_,__)=>SaveQuality();audioBufferChoice.SelectionChanged+=(_,__)=>SaveQuality();effectChoice.SelectionChanged+=(_,__)=>SaveQuality();sharpChoice.SelectionChanged+=(_,__)=>SaveQuality();
            experiment78.SelectionChanged+=(_,__)=>SaveQuality();
            SaveQuality();ReadHdmi();
        }
        private SwapChainPanel videoElement;
        private bool gpuActive;
        private TextBlock videoHud;
        private Button videoShow;
        private sealed class PlaybackFeed { public readonly uint Generation; public PlaybackFeed(uint g){Generation=g;} }
        private PlaybackFeed videoFeed;
        private string videoError="";
        private readonly byte[] videoMetrics=new byte[144];
        private CheckBox labVideo77,labNet77;
        private ComboBox labBudget77;
        private int videoFlags77;
        private int traceMode8=-1;
        // An explicit, local opt-in for lab captures. The ordinary HUD never writes a file.
        private async void SaveTrace8(byte[] data,int mode){
            try {
                var name="lab-r8-L2.bin";
                var file=await ApplicationData.Current.LocalFolder.CreateFileAsync(name,CreationCollisionOption.ReplaceExisting);
                await FileIO.WriteBytesAsync(file,data);
            } catch(Exception) { /* optional diagnostics must never prevent disconnect */ }
        }
        private string hdmiModes77="HDMI modes unavailable";
        private uint checkedWidth77,checkedHeight77;
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_lab_config(int fast,int net,int budget,int measure);
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_lab_stats([Out] ulong[] values,int count);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_lab_stats([Out] ulong[] values,int count);
        private readonly ulong[] labNative77=new ulong[17],labGpu77=new ulong[26];
        private CheckBox LabOption77(string label,string key){
            var settings=ApplicationData.Current.LocalSettings.Values;
            var box=new CheckBox{Content=label,IsChecked=settings.ContainsKey(key)&&settings[key] is bool&&(bool)settings[key]};
            box.Checked+=(_,__)=>settings[key]=true;
            box.Unchecked+=(_,__)=>settings[key]=false;
            return box;
        }
        private void PrepareLab77(){
            bool fast=labVideo77.IsChecked==true;
            int ms=labBudget77.SelectedIndex==2?2:labBudget77.SelectedIndex==1?4:16;
            videoFlags77=(videoWake.IsChecked==true?1:0)|(fast?2:0);
            if(presentationProbe.IsChecked==true && (pacingChoice.SelectedIndex==2)){
                try {
                    if(System.IO.File.Exists(System.IO.Path.Combine(ApplicationData.Current.LocalFolder.Path,"lab-r8-trace.on")))
                        videoFlags77|=8;
                } catch(Exception) { /* missing or inaccessible marker means no capture */ }
            }
            checkedWidth77=checkedHeight77=0;
            hdmiModes77="HDMI modes unavailable";
            if(chiaki_uwp_lab_config(fast?1:0,labNet77.IsChecked==true?1:0,ms,(videoFlags77&8)!=0?3:(presentationProbe.IsChecked==true?1:0))!=0)
                throw new InvalidOperationException("Video Lab settings require a stopped session.");
        }
        private static string Bin77(ulong us){
            return us>100000?">=100":(us/1000.0).ToString("F2");
        }
        private static string Pair77(ulong[] data,int index){
            return data[index]==0?"n/a":Bin77(data[index+1])+"/"+Bin77(data[index+2])+" ("+data[index]+")";
        }
        private string LabPage77(){
            var n=labNative77;var g=labGpu77;
            if(chiaki_uwp_lab_stats(n,n.Length)!=0||chiaki_gpu_lab_stats(g,g.Length)!=0)return "Lab counters unavailable";
            string network=n[16]==0?"Off":n[12]==1?"Cached event":"Stock event";
            return $"Video fast {n[15]} | pool hits/heap {n[9]}/{n[10]} | Network {network} | RX reuse {n[11]} | reorder {n[14]}ms skipped {n[13]}\n"+
                   $"{hdmiText} | {hdmiModes77}\n"+
                   "P95/P99 ms (samples), 0.25ms bins | DXGI diagnostics required\n"+
                   $"First unit to sample {Pair77(n,0)} | reorder wait {Pair77(n,3)} | FEC {Pair77(n,6)}\n"+
                   $"Queue {Pair77(g,0)} | decode {Pair77(g,3)} | ready to draw {Pair77(g,6)} | draw to submit {Pair77(g,9)}\n"+
                   $"Enqueue to submit {Pair77(g,12)} | to matched refresh {Pair77(g,15)} | to first DXGI observation {Pair77(g,18)}\n"+
                   "Client timing only. Observation includes polling delay.";
        }

        private CheckBox presentationProbe, reuseGpu, videoWake;
        private readonly ulong[] presentDiag=new ulong[30];
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_presentation_stats([Out] ulong[] values,int count);
        private string PresentDiagnostics(){
            if(chiaki_gpu_presentation_stats(presentDiag,presentDiag.Length)!=0)return "DXGI display stats: unavailable";
            var d=presentDiag;
            if(d[0]==0)return "DXGI display stats: disabled";
            string submit=d[23]==0?"warming":$"{d[24]/1000.0/d[23]:F1}/{d[25]/1000.0:F1}ms avg/max | >25ms {d[26]} >50ms {d[27]}";
            string cost=d[4]==0?"n/a":$"{d[28]/1000.0/d[4]:F2}/{d[22]/1000.0:F2}ms";
            if(d[1]!=1||d[20]>1000000){string st=d[1]==2?"disjoint":d[1]==3?"unsupported/error":d[1]==4?"zero counters":d[1]==1?"stale":"warming";
                return $"DXGI display stats: {st} HR 0x{d[2]:X8} | valid {d[5]} / calls {d[4]} | disjoint {d[6]} errors {d[7]} zero {d[8]}\nSubmit gap {submit} | query avg/max {cost}";}
            string obs=d[19]==0?"warming":(d[18]/1000.0).ToString("F1")+"/s";
            string ahead=d[17]==ulong.MaxValue?"n/a":d[17].ToString();
            string refresh=d[11]==0?"n/a":$"{d[12]/(double)d[11]:F2}/{d[14]} vblanks avg/max | >1 {d[13]}/{d[11]}";
            return $"DXGI observed {obs} (lower bound) | ID {d[16]}/{d[15]} | ID lead {ahead} | unseen IDs {d[10]}\nAdjacent cadence {refresh} | stat age {d[20]/1000.0:F1}ms | unchanged {d[29]/1000.0:F1}ms\nSubmit gap {submit} | query avg/max {cost} | poll max {d[21]/1000.0:F1}ms | valid {d[5]}/{d[4]} reset {d[6]}";
        }

        private readonly ulong[] gpuStats=new ulong[109];
        private readonly byte[] ffLogBytes=new byte[256];
        private ulong lastDecoded,lastPresented;
        private double lastGpuTime,decodeRate,presentRate;
        private readonly System.Diagnostics.Stopwatch gpuClock=new System.Diagnostics.Stopwatch();
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern uint chiaki_uwp_video_generation();
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_video_metrics(uint generation,[Out] byte[] data,int length);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_start(uint generation,IntPtr panel,uint width,uint height,int copyMode,int codecMode,int paceMode,int effect,int strength,int opt,int presentationDiagnostics,int reuseMode,int videoWakeMode);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_last_log([Out] byte[] data,int length);
        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_video_recover(uint generation);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern void chiaki_gpu_stop();
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_stop8([Out] byte[] data,int cap);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_init_stage();
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_init_error();
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_stats([Out] ulong[] values,int count);
        [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_resize(float width,float height);
        private void ResizeGpu() {
            if(gpuActive && videoElement.ActualWidth>0 && videoElement.ActualHeight>0) {
                try { panelW=videoElement.ActualWidth;panelH=videoElement.ActualHeight;panelSX=videoElement.CompositionScaleX;panelSY=videoElement.CompositionScaleY; int rc=chiaki_gpu_resize((float)panelW,(float)panelH); if(rc<0) videoError="GPU resize: 0x"+rc.ToString("X8"); } catch(Exception ex){videoError=Error(ex);}
            }
        }
        private void BuildVideoView(ScrollViewer home)
        {
            homeView=home;
            appRoot=new Grid { Background=new SolidColorBrush(Colors.Black) };
            appRoot.Children.Add(home);
            videoRoot=new Grid { Background=new SolidColorBrush(Colors.Black), Visibility=Visibility.Collapsed, RequestedTheme=ElementTheme.Dark };
            videoElement=new SwapChainPanel { HorizontalAlignment=HorizontalAlignment.Stretch, VerticalAlignment=VerticalAlignment.Stretch };
            videoElement.SizeChanged+=(_,__)=>ResizeGpu();
            videoElement.CompositionScaleChanged+=(_,__)=>ResizeGpu();
            videoRoot.Children.Add(videoElement);
            startupCover=new Grid {Background=new SolidColorBrush(Colors.Black),IsHitTestVisible=false};
            videoRoot.Children.Add(startupCover);
            var hudContent=new StackPanel();
            videoHudTitle=ExitText("Waiting for video",17);videoHudTitle.Foreground=ExitBrush(255,177,203,235);videoHudTitle.Margin=new Thickness(0,0,0,3);
            videoHud=ExitText("",12);hudContent.Children.Add(videoHudTitle);hudContent.Children.Add(videoHud);
            videoBar=new Border{Background=ExitBrush(222,15,18,24),CornerRadius=new CornerRadius(5),BorderThickness=new Thickness(1),BorderBrush=ExitBrush(200,53,64,79),IsHitTestVisible=false,Child=hudContent};
            videoRoot.Children.Add(videoBar);videoRoot.SizeChanged+=(_,__)=>ResizeHud();ApplyHudLayout();BuildExitMenu();appRoot.Children.Add(videoRoot);
            var page=new Page{RequiresPointer=RequiresPointer.Never,Content=appRoot};
            Window.Current.Content=page;
        }
        private void ShowVideo()
        {
            if(!gpuActive || !active) return;
            homeView.Visibility=Visibility.Collapsed; videoRoot.Visibility=Visibility.Visible;
            CloseExitMenu(); exitGuard=true;ApplyHudLayout();
            ResetChord(); chordHeld=true; neutralSent=true; ResizeGpu();
        }
        private void ShowDiagnostics()
        {
            StopFastInput();inputLast=0;
            CloseExitMenu(); StopHaptics();
            NeutralPad();
            videoRoot.Visibility=Visibility.Collapsed; homeView.Visibility=Visibility.Visible;
            if(active&&!settingsOpen){PaintHome();RestoreHomeFocus(disconnect);}
        }
        // Positions 4 and 5 are UI-only. Never pass retired sync/clock modes to DXGI.
        private static int NativePace(int index){
            return index==4?12:index==5?13:index;
        }
        private static string PaceName(ulong mode){
            switch(mode){
                case 0:return "Immediate L1";
                case 1:return "Display locked";
                case 2:return "Immediate L2";
                case 3:return "Early EASU";
                case 12:return "Immediate L2+";
                case 13:return "Early EASU+";
                default:return "Unknown";
            }
        }
        private void StartVideo(bool keepAudio=false)
        {
            StopVideo(keepAudio); videoError=""; startupCover.Visibility=Visibility.Visible; ReadHdmi();
            videoFeed=new PlaybackFeed(chiaki_uwp_video_generation());
            lastDecoded=lastPresented=0; lastGpuTime=decodeRate=presentRate=0; head4=count4=0;gpuClock.Restart();ResetHudSnapshot();
            IntPtr ptr=IntPtr.Zero;
            try {
                ptr=Marshal.GetIUnknownForObject(videoElement);
                uint width=RenderWidth(); uint height=width*9/16;
                int rc=chiaki_gpu_start(videoFeed.Generation,ptr,width,height,textureChoice.SelectedIndex==0?1:0,requestedCodec,NativePace(pacingChoice.SelectedIndex),activeEffect,activeSharp,activeOpt,presentationProbe.IsChecked==true?1:0,reuseGpu.IsChecked==true?1:0,videoFlags77 | ((((videoFlags77&8)!=0 ) && hdmiHz>=23 && hdmiHz<=240) ? ((int)Math.Round(hdmiHz*100.0)<<8) : 0));
                if(rc!=0) throw new InvalidOperationException("D3D11 start stage "+chiaki_gpu_init_stage()+" HRESULT 0x"+rc.ToString("X8")+" FFmpeg "+chiaki_gpu_init_error());
                traceMode8=(videoFlags77&8)!=0?pacingChoice.SelectedIndex:-1;
                gpuActive=true;
                ShowVideo();
            } finally { if(ptr!=IntPtr.Zero) Marshal.Release(ptr); }
        }
        private void StopVideo(bool keepAudio=false)
        {
            StopFastInput();inputLast=0;
            StopHaptics();NeutralPad(); if(!keepAudio) StopAudio();
            if(gpuActive) {
                bool closed8=false;
                if(traceMode8>=0){
                    try {
                        var data=new byte[(16+8192*(14+28))*8];
                        int n=chiaki_gpu_stop8(data,data.Length);
                        closed8=true;
                        if(n==data.Length)SaveTrace8(data,traceMode8);
                    } catch(Exception) { /* fall back to the original stop entry */ }
                }
                if(!closed8) { try { chiaki_gpu_stop(); } catch(Exception ex){ videoError=Error(ex); } }
                traceMode8=-1;
            }
            gpuActive=false; videoFeed=null;
            if(videoRoot!=null) ShowDiagnostics();
        }
                [DllImport("chiaki_uwp_gpu.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_gpu_r4([Out] ulong[] values,int count);
        private readonly ulong[] detail4=new ulong[50];
        private struct RatePoint4 {public double t;public ulong rx,dec,sub;}
        private readonly RatePoint4[] window4=new RatePoint4[300];
        private int head4,count4;
        private void Record4(double now){
            var p=new RatePoint4{t=now,rx=BitConverter.ToUInt64(streamStats,16),dec=gpuStats[0],sub=gpuStats[1]};
            if(count4>0){
                var last=window4[(head4+count4-1)%window4.Length];
                if(now<last.t||p.rx<last.rx||p.dec<last.dec||p.sub<last.sub)count4=0;
            }
            while(count4>0&&(count4>=window4.Length||now-window4[head4].t>60.125)){
                head4=(head4+1)%window4.Length;count4--;
            }
            window4[(head4+count4)%window4.Length]=p;count4++;
        }
        private string Rates4(){
            if(count4<2)return "60s RX/Dec/Sub: warming";
            var a=window4[head4];var b=window4[(head4+count4-1)%window4.Length];
            double dt=b.t-a.t;
            if(dt<59.5)return $"60s RX/Dec/Sub: warming {dt:F0}s";
            return $"60s RX/Dec/Sub: {(b.rx-a.rx)/dt:F3} / {(b.dec-a.dec)/dt:F3} / {(b.sub-a.sub)/dt:F3}";
        }
        private static string Tail4(ulong[] a,int i){
            return a[i]==0?"--":Bin77(a[i+1])+"/"+Bin77(a[i+2]);
        }
        private string PacingPage4(){
            try{
                var a=detail4;
                if(chiaki_gpu_r4(a,a.Length)!=0||a[39]!=4)return "R4 snapshot unavailable";
                ulong mode=gpuStats[64];
                bool split=mode==3||mode==13;
                bool trial=mode==12||mode==13;
                string status=gpuStats[30]==1?"waitable":"fallback";
                bool configuredL2=activeOpt==268&&activeEffect==1&&activeSharp==10&&requestedCodec!=2&&gpuStats[29]==0;
                if(mode==12||mode==2){
                    if(!configuredL2)status="L2 only (F / SDR / direct / RCAS 1.0 required)";
                    else if(gpuStats[30]!=1||gpuStats[65]!=2)status="L2 slot fallback";
                    else status=gpuStats[60]==6?"F / L2 armed":"L2 armed / check F on page 5";
                }else if(split){
                    if(activeEffect!=1||activeSharp==0)status="split off (FSR 1.0 + RCAS required)";
                    else if(gpuStats[30]!=1)status="slot fallback";
                    else status=gpuStats[66]>0?"split active":"waiting for first split";
                }
                string cover=a[37]==0||presentationProbe.IsChecked!=true?"n/a":(100.0*a[36]/a[37]).ToString("F1")+"%";
                // R21 counted only conditional L2 work. Dedicated Early uses the late-stage totals.
                ulong attempts=split?gpuStats[66]:a[16];
                ulong kept=split?(attempts>gpuStats[68]?attempts-gpuStats[68]:0UL):a[17];
                string extra="";
                if(trial){
                    string priority=a[48]==1?"raised":a[48]==2?"default":"pending";
                    extra=$"Split no flush / flush {a[40]}/{a[41]} | slot errors {a[49]} | priority {priority}\n";
                    if(mode==12)extra+=$"Flight recheck / reopened / blocked {a[45]}/{a[46]}/{a[47]} | short cooldowns / steps {a[43]}/{a[44]}\n";
                    else extra+=$"Newer frame taken before draw {a[42]}\n";
                }
                return $"{PaceName(mode)} | {status} | DXGI limit {gpuStats[65]}\n"+
                    Rates4()+"\n"+
                    $"Skips startup/runtime {a[0]}/{a[1]} | replaced slot/draw/other {a[2]}/{a[3]}/{a[4]}\n"+
                    $"Recovery {a[5]} FIFO {a[6]} epoch {a[7]} aborted {a[8]} busy {a[9]} other {a[10]}\n"+
                    $"P95/P99 ms   Submit gap {Tail4(a,27)} | slot wait {Tail4(a,30)} | lock {Tail4(a,33)}\n"+
                    $"Buffers {a[21]} | D3D11 reuse {(gpuStats[76]!=0?"On":"Off")} | views hit {gpuStats[79]} | events reused {gpuStats[78]}\n"+
                    $"Early EASU {attempts} | kept {kept} | late aborts {gpuStats[68]}\n"+extra+
                    $"Matched coverage {cover} | warmup {gpuStats[16]} | GPU copies {gpuStats[6]}";
            }catch(Exception){return "Frame pacing data unavailable";}
        }
        private void PollVideo()
        {
            if(videoFeed==null || !gpuActive) return;
            try {
                if(qpArmed&&active&&!busy&&!suspended&&ownedSessionState==2&&!qpRequestAttempted)qpRequestAttempted=chiaki_uwp_qp_request()==1;
                if(chiaki_uwp_video_metrics(videoFeed.Generation,videoMetrics,videoMetrics.Length)!=0 || chiaki_gpu_stats(gpuStats,gpuStats.Length)!=0) return;
                double now=gpuClock.Elapsed.TotalSeconds, dt=now-lastGpuTime;Record4(now);
                if(dt>=1) { decodeRate=(gpuStats[0]-lastDecoded)/dt; presentRate=(gpuStats[1]-lastPresented)/dt; lastDecoded=gpuStats[0]; lastPresented=gpuStats[1]; lastGpuTime=now; ReadHdmi(); }
                ulong q=BitConverter.ToUInt64(videoMetrics,0), drops=BitConverter.ToUInt64(videoMetrics,8), idrs=BitConverter.ToUInt64(videoMetrics,16);
                long state=unchecked((long)gpuStats[7]); int err=unchecked((int)gpuStats[8]);
                if(gpuStats[1]>=3&&startupCover.Visibility==Visibility.Visible)startupCover.Visibility=Visibility.Collapsed;
                if(!hudEnabled&&state>=0&&videoRoot.Visibility==Visibility.Visible&&!qpArmed)return;
                double avg=gpuStats[5]>0?gpuStats[4]/1000.0/gpuStats[5]:0;
                string metrics=$"D3D11VA {(CodecLabel())} | RX {sampleRate:F1}/s {rate:F2} Mbps | Decode {decodeRate:F1}/s | Submit {presentRate:F1}/s\nDecoded {gpuStats[0]} | Submitted {gpuStats[1]} | Client skips {gpuStats[2]} | Decode/render errors {gpuStats[3]}\nCPU submit+receive {avg:F2}ms avg | GPU copies {gpuStats[6]} | Queue {q}/32 | Queue drops {drops} | IDR {idrs}\nGPU state {state} | Last code {err} (0x{err:X8})";
                int presentStart=metrics.Length;
                metrics+="\n"+PresentDiagnostics();

                string pace=PaceName(gpuStats[64]);
                metrics+=$"\n{(gpuStats[29]==1?"GPU Copy":gpuStats[6]>0?"Direct + fallback":"Zero Copy")} | {pace} | DXGI limit {gpuStats[65]} | Queue {gpuStats[22]}/{(gpuStats[34]==1?1:3)} | GPU in-flight {gpuStats[23]}/4 peak {gpuStats[75]} | Drops {gpuStats[17]}";
                metrics+=$"\nPresent busy {gpuStats[18]} | Sync late {gpuStats[19]} | Occluded {gpuStats[20]} | GPU waits {gpuStats[21]} | Query errors {gpuStats[26]}";
                int queueStart=metrics.Length;
                metrics+=$"\nRecovery {BitConverter.ToUInt64(videoMetrics,40)} | IDR requests {BitConverter.ToUInt64(videoMetrics,48)} | FEC fail {BitConverter.ToUInt64(videoMetrics,56)} | Decoder recovery {gpuStats[24]} | FFmpeg E/W {gpuStats[27]}/{gpuStats[28]}";
                metrics+=$"\nD3D11 reuse {(gpuStats[76]!=0?"On":"Off")} | event new/reuse {gpuStats[77]}/{gpuStats[78]} | plane hit/miss/bypass {gpuStats[79]}/{gpuStats[80]}/{gpuStats[81]}";
                if(gpuStats[82]>0&&gpuStats[85]>0)metrics+=$"\nContext lock wait draw {gpuStats[83]/1000.0/gpuStats[82]:F3}/{gpuStats[84]/1000.0:F3}ms | present {gpuStats[86]/1000.0/gpuStats[85]:F3}/{gpuStats[87]/1000.0:F3}ms avg/max";
                double waitAvg=gpuStats[32]>0?gpuStats[31]/1000.0/gpuStats[32]:0;
                double presentAvg=gpuStats[1]+gpuStats[18]>0?gpuStats[25]/1000.0/(gpuStats[1]+gpuStats[18]):0;
                ulong reads=BitConverter.ToUInt64(videoMetrics,32);
                double queueAvg=reads>0?BitConverter.ToUInt64(videoMetrics,88)/1000.0/reads:0;
                metrics+=$"\nDXGI {(gpuStats[30]==1?"waitable":gpuStats[30]==2?"fallback after timeout":"fallback")} | Wait {waitAvg:F1}ms / timeout {gpuStats[33]} | Present {presentAvg:F2}ms avg";
                metrics+=$"\nIDR received {BitConverter.ToUInt64(videoMetrics,64)} | Queue overflow {BitConverter.ToUInt64(videoMetrics,72)} | Highwater {BitConverter.ToUInt64(videoMetrics,80)}/32 | Queue age {queueAvg:F1}/{BitConverter.ToUInt64(videoMetrics,96)/1000.0:F1}ms avg/max";
                ulong gaps=BitConverter.ToUInt64(videoMetrics,104);
                if(gaps>0)metrics+=$"\nVideo VCL callback gap {BitConverter.ToUInt64(videoMetrics,112)/1000.0/gaps:F1}/{BitConverter.ToUInt64(videoMetrics,120)/1000.0:F1}ms avg/max | >25/50ms {BitConverter.ToUInt64(videoMetrics,128)}/{BitConverter.ToUInt64(videoMetrics,136)}";
                metrics+=$"\nVideo wake {(gpuStats[88]!=0?"Event":"Poll")} | read/empty {gpuStats[89]}/{gpuStats[90]}";
                int timingStart=metrics.Length;
                double stages=gpuStats[91];
                if(stages>0){
                    metrics+=$"\nStage avg/max ms: queue+read {gpuStats[92]/1000.0/stages:F1}/{gpuStats[93]/1000.0:F1} | decode {gpuStats[95]/1000.0/stages:F1}/{gpuStats[96]/1000.0:F1}";
                    metrics+=$"\nReady->draw {gpuStats[98]/1000.0/stages:F1}/{gpuStats[99]/1000.0:F1} | draw->submit {gpuStats[101]/1000.0/stages:F1}/{gpuStats[102]/1000.0:F1}";
                    metrics+=$"\nAge >50/100ms {gpuStats[104]}/{gpuStats[105]} | stage >50ms {gpuStats[94]}/{gpuStats[97]}/{gpuStats[100]}/{gpuStats[103]} | n {gpuStats[91]}";
                }
                double timingN=gpuStats[35];
                if(timingN>0)metrics+=$"\nClient enqueue->Present {gpuStats[36]/1000.0/timingN:F1}ms avg / {gpuStats[37]/1000.0:F1} max | p95 {(gpuStats[42]>=250?"250+":gpuStats[42].ToString())}ms";
                else metrics+="\nClient timing: waiting for correlated frames";
                if(timingN>0)metrics+=$"\nEnqueue->decoded {gpuStats[38]/1000.0/timingN:F1} | decoded->draw {gpuStats[69]/1000.0/timingN:F1} | draw->Present {gpuStats[70]/1000.0/timingN:F1} ms | stale {gpuStats[41]}";
                if(gpuStats[71]>0)metrics+=$"\nGPU done observed (poll upper bound): enqueue {gpuStats[72]/1000.0/gpuStats[71]:F1}ms / max {gpuStats[73]/1000.0:F1} | submit {gpuStats[74]/1000.0/gpuStats[71]:F1}ms | n {gpuStats[71]}";
                if(gpuStats[66]>0)metrics+=$"\nLate slot (check / wait / lock) {gpuStats[67]/1000.0/gpuStats[66]:F1}ms | attempts {gpuStats[66]} | aborted {gpuStats[68]}";
                int hdrStart=metrics.Length;
                metrics+=$"\nReq 1920x1080 | Dec {gpuStats[9]}x{gpuStats[10]} | RT {gpuStats[11]}x{gpuStats[12]} | SC {gpuStats[13]}x{gpuStats[14]}";
                metrics+=$"\n{hdrStatus} | Surface {gpuStats[43]}bit | TRC {gpuStats[44]} / matrix {gpuStats[45]} / primaries {gpuStats[46]} | HDR frames {gpuStats[47]}";
                if(gpuStats[43]>0){
                    string range=gpuStats[106]==2?"Full":gpuStats[106]==1?"Limited":"Unspecified -> Limited";
                    metrics+=$"\nSource range {range} | HDR metadata unspecified/conflict {gpuStats[107]}/{gpuStats[108]} frames";
                }
                metrics+=$"\nEffect {(activeEffect==1?"FSR1/RCAS":activeEffect==2?"CAS":activeEffect==3?"FSR EASU+CAS":"Off")} | Sharp {activeSharp/10.0:F1} | Enhanced frames {gpuStats[48]}";
                metrics+=$"\nFSR opt {gpuStats[56]} | EASU {(gpuStats[60]==8?"M HW Bilinear":gpuStats[60]==7?"K Sep L3":gpuStats[60]==6?"F RGB CS":gpuStats[60]==5?"CS shared tile":gpuStats[60]==4?"CS fixed2x 256":gpuStats[60]==3?"CS fixed2x 64":gpuStats[60]==2?"CS min16":gpuStats[60]==1?"CS FP32":gpuStats[57]==1?"PS min16":"PS FP32")} | RCAS {(activeEffect==1&&activeSharp>0?(gpuStats[58]==1?"min16":"FP32"):"unused")} | Scaled texture {((activeEffect==1||activeEffect==3)&&activeSharp>0?(gpuStats[60]==8?"R16F":gpuStats[60]==7?"R16F+RG32F":gpuStats[59]==1?"RGB10A2":"RGBA16F"):"unused")}";
                metrics+=$" | PQ {((gpuStats[61]&1)!=0?((gpuStats[61]&2)!=0?"LUT fast output":"LUT"):"math / unused")}";
                double gpuN=gpuStats[49];
                if(gpuN>0)metrics+=$"\nGPU P95 {gpuStats[62]/10.0:F1}ms / P99 {gpuStats[63]/10.0:F1}ms (50ms bucket cap)";
                if(gpuN>0)metrics+=$"\nGPU draw {gpuStats[50]/1000.0/gpuN:F2}ms avg / {gpuStats[54]/1000.0:F2} max | YUV/HDR {gpuStats[51]/1000.0/gpuN:F2} | EASU {gpuStats[52]/1000.0/gpuN:F2} | Sharp/output {gpuStats[53]/1000.0/gpuN:F2} ms | n {gpuStats[49]}";
                else metrics+="\nGPU draw timing: pending / unavailable";
                metrics+=$"\n{hdmiText} | Panel {panelW:F0}x{panelH:F0} DIP | Scale {panelSX:F2}/{panelSY:F2}";
                int netStart=metrics.Length;
                metrics+=$"\n{((requestedFixed?"Fixed (cap 0%)":"Adaptive (cap 5%)")+(requestedHint?" + start hint":""))} target {(requestedMbps+" Mbps")} | Video avg {averageRate:F2} peak(1s+) {peakRate:F2} Mbps";
                metrics+="\n"+NetDiagnostics()+"\n"+TrafficDiagnostics();
                metrics+="\n"+QpDiagnostics();
                metrics+=$"\nLost video frames {BitConverter.ToUInt64(streamStats,32)} | Corrupt {gpuStats[15]} | Warmup {gpuStats[16]}";
                string audio=AudioDiagnostics(false),input=InputHudDiagnostics();
                string test78=netStatsOk&&netStats[28]>0&&(netStats[35]==1||netStats[35]==3)?"ACK V"+netStats[28]+" | ":"";
                hudCompactTitle=$"{test78}Submit {presentRate:F1} FPS  |  {CodecLabel()}  |  {rate:F2} Mbps";
                hudCompactBody=pace+"  |  "+$"Decode stage {(stages>0?(gpuStats[95]/1000.0/stages).ToString("F2")+" ms":"n/a")}  |  GPU {(gpuN>0?(gpuStats[50]/1000.0/gpuN).ToString("F2")+" ms":"n/a")}";
                hudPages=new[]{metrics.Substring(0,presentStart),metrics.Substring(presentStart,queueStart-presentStart).TrimStart('\n'),metrics.Substring(queueStart,timingStart-queueStart).TrimStart('\n'),metrics.Substring(timingStart,hdrStart-timingStart).TrimStart('\n'),metrics.Substring(hdrStart,netStart-hdrStart).TrimStart('\n'),metrics.Substring(netStart).TrimStart('\n'),audio,input+"\n"+HapticDiagnostics(),hudPage==8?LabPage77():"",hudPage==9?PacingPage4():""};
                hudError="";UpdateHudView();
                streamStatus.Text+="\n"+metrics+(chiaki_gpu_last_log(ffLogBytes,ffLogBytes.Length)==0?"\nFFmpeg: "+CString(ffLogBytes,0,256):"")+"\n"+audio+"\n"+input+(videoError.Length>0?"\n"+videoError:"");
                if(chiaki_uwp_last_logs(logBytes,logBytes.Length)==0) streamStatus.Text+="\nLast warning: "+CString(logBytes,0,256)+"\nLast error: "+CString(logBytes,256,256);
                if(state<0) { videoError="GPU pipeline failed: 0x"+err.ToString("X8"); result.Text=videoError; ShowDiagnostics(); }
            } catch(Exception ex) { hudError=Error(ex);UpdateHudView(); }
        }
        private Button connect, disconnect;
        private TextBlock streamStatus;
        private bool active, suspended;
        private bool hasSaved;
        private Task streamOperation = Task.CompletedTask;
        private readonly byte[] streamStats = new byte[13 * 8];
        private readonly System.Diagnostics.Stopwatch streamClock = new System.Diagnostics.Stopwatch();
        private double previousTime, rate, sampleRate, averageRate;
        private ulong previousBytes, previousSamples;
        [DllImport("chiaki_uwp_probe.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)]
        private static extern int chiaki_uwp_stream_start([In] byte[] host, [In] byte[] record, int len, int bitrateKbps,int codecMode,int hapticMode,int fixedTarget);
        [DllImport("chiaki_uwp_probe.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)]
        private static extern int chiaki_uwp_stream_stop();
        [DllImport("chiaki_uwp_probe.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)]
        private static extern int chiaki_uwp_stream_stats([Out] byte[] stats, int len);


        [DllImport("chiaki_uwp_probe.dll",CallingConvention=CallingConvention.Cdecl,ExactSpelling=true)]
        private static extern int chiaki_uwp_wake(byte[] host,byte[] record,int len);
        // v0.0.35: single saved-console home; settings retain all existing controls.
        private StackPanel homeSection,settingsSection,hostMenu;
        private Button consoleCard,settingsButton,settingsBack,restButton;
        private TextBlock hostState,hostProfile,hostName,homeMessage;
        private string savedHost="",savedNick="";
        private int powerState,probeEpoch;
        private ulong ownedSessionState; // native 1 connecting, 2 connected, 3 login PIN, 4 ended
        private bool restOnly,autoCleanupAttempted;
        private bool discoveryRunning,settingsOpen;
        private long lastProbe;
        private static int DiscoveryStatus(string packet){
            var lines=packet.TrimEnd('\0').Replace("\r","").Split('\n');
            if(lines.Length<2)return 0;
            var status=lines[0].Split(' ');if(status.Length<2||status[0]!="HTTP/1.1")return 0;
            bool ps5=false,version=false;
            foreach(string line in lines){int colon=line.IndexOf(':');if(colon<0)continue;
                string key=line.Substring(0,colon).Trim(),value=line.Substring(colon+1).Trim();
                if(key.Equals("host-type",StringComparison.OrdinalIgnoreCase))ps5=value=="PS5";
                if(key.Equals("device-discovery-protocol-version",StringComparison.OrdinalIgnoreCase))version=value=="00030010";
            }
            if(!ps5||!version)return 0;return status[1]=="200"?1:status[1]=="620"?2:0;
        }
        private async Task<int> DiscoverOnce(string host){
            try{
                using(var socket=new Windows.Networking.Sockets.DatagramSocket()){
                    var answer=new TaskCompletionSource<int>();
                    socket.MessageReceived+=(sender,e)=>{
                        try{
                            if(e.RemoteAddress.CanonicalName!=host)return;
                            using(var reader=e.GetDataReader()){
                                if(reader.UnconsumedBufferLength>4096)return;
                                var bytes=new byte[reader.UnconsumedBufferLength];reader.ReadBytes(bytes);
                                int state=DiscoveryStatus(Encoding.ASCII.GetString(bytes));if(state!=0)answer.TrySetResult(state);
                            }
                        }catch{}
                    };
                    var send=SendDiscoveryAsync(socket,host);
                    if(await Task.WhenAny(send,Task.Delay(650))!=send||!await send)return 0;
                    return await Task.WhenAny(answer.Task,Task.Delay(650))==answer.Task?await answer.Task:0;
                }
            }catch{return 0;}
        }
        private async Task<bool> SendDiscoveryAsync(Windows.Networking.Sockets.DatagramSocket socket,string host){
            try{
                await socket.BindServiceNameAsync("");
                using(var writer=new Windows.Storage.Streams.DataWriter(await socket.GetOutputStreamAsync(new Windows.Networking.HostName(host),"9302"))){
                    writer.WriteBytes(Encoding.ASCII.GetBytes("SRCH * HTTP/1.1\ndevice-discovery-protocol-version:00030010\n\0"));
                    await writer.StoreAsync();writer.DetachStream();
                }
                return true;
            }catch{return false;}
        }
        private async Task<int> DiscoverTwice(string host){int state=await DiscoverOnce(host);return state!=0||suspended?state:await DiscoverOnce(host);}
        private async void RefreshHostStatus(){
            if(discoveryRunning||homeConfirm||busy||active||suspended||!windowActive||!hasSaved||String.IsNullOrEmpty(savedHost)||homeView==null||homeView.Visibility!=Visibility.Visible||settingsOpen)return;
            long now=InputNow();if(lastProbe!=0&&InputMs(lastProbe,now)<5000)return;
            lastProbe=now;discoveryRunning=true;int epoch=probeEpoch;string host=savedHost;
            try{int state=await DiscoverTwice(host);if(epoch==probeEpoch&&!busy&&!active&&host==savedHost){powerState=state;PaintHome();}}
            finally{discoveryRunning=false;}
        }
        private bool CanConnectHome(){return ready&&hasSaved&&!busy&&!active&&!suspended;}
        private bool CanDisconnectHome(){return active&&!busy&&!suspended;}
        private bool CanRestHome(){return !busy&&!suspended&&(active?ownedSessionState==2:ready&&hasSaved&&powerState==1);}
        private void PaintHome(){
            if(consoleCard==null||homeView!=null&&homeView.Visibility!=Visibility.Visible)return;
            string clockText=DateTime.Now.ToString("HH:mm");
            if(wallClock.Text!=clockText)wallClock.Text=clockText;
            if(settingsOpen)return;
            hostName.Text=hasSaved?"PlayStation 5 Pro":"Add console";
            hostState.Text=!hasSaved?"Pairing required":busy?"Working…":active?(ownedSessionState==2?"Streaming":ownedSessionState==4?"Session ended":ownedSessionState==3?"Login PIN required":"Connecting…"):powerState==1?"Ready to connect":powerState==2?"Rest mode":"Checking console";
            statusDot.Background=active||powerState==1?ExitBrush(255,105,248,204):powerState==2?ExitBrush(255,255,189,111):Muted;
            hostProfile.Text=hasSaved?("1080p60   ·   "+(codecChoice.SelectedIndex==2?"HEVC HDR":codecChoice.SelectedIndex==1?"HEVC SDR":"H.264")+"   ·   "+SelectedMbps()+" Mbps   ·   "+(experiment78.SelectedIndex==1?"V20":"V12")):"Pair your PS5 on the local network.";
            mainLabel.Text=hasSaved?"Local Connect":"Pair console";
            Windows.UI.Xaml.Automation.AutomationProperties.SetName(connect,mainLabel.Text);
            connect.Visibility=active?Visibility.Collapsed:Visibility.Visible;
            connect.Opacity=!hasSaved||CanConnectHome()?1:0.6;
            disconnect.Visibility=active?Visibility.Visible:Visibility.Collapsed;
            disconnect.Opacity=CanDisconnectHome()?1:0.6;
            restButton.Visibility=hasSaved?Visibility.Visible:Visibility.Collapsed;
            restButton.Opacity=CanRestHome()?1:0.46;
            videoShow.Visibility=active&&gpuActive?Visibility.Visible:Visibility.Collapsed;
            settingsButton.XYFocusDown=active?(gpuActive?videoShow:disconnect):connect;
            string message=result==null?"":result.Text??"";
            if(message=="Connect saved console or pair below."||message.StartsWith("PAIRING SUCCESS"))message="";
            homeMessage.Text=message.Split('\n')[0];
        }
        private Button HomeButton(string label){return new Button{Content=label,FontSize=18,MinHeight=42,MinWidth=180,Padding=new Thickness(14,6,14,6),HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,3,0,3),Background=ExitBrush(255,28,33,41),Foreground=White,BorderBrush=ExitBrush(255,45,52,64),BorderThickness=new Thickness(1),RequiresPointer=RequiresPointer.Never};}
        // Frozen, hash-verified artwork packaged locally; no network image requests.
        private Windows.UI.Xaml.Controls.Image BrandImage(string file){
            return new Windows.UI.Xaml.Controls.Image{Source=new Windows.UI.Xaml.Media.Imaging.BitmapImage(new Uri("ms-appx:///"+file)),Stretch=Stretch.Uniform,IsHitTestVisible=false};
        }
        // v0.0.36: settings navigation only. The original controls, handlers and
        // storage keys remain the same objects; no quality presets are migrated.
        private readonly string[] settingsNames={"General","Video","Audio","Controller","Automation","Advanced","About"};
        private StackPanel[] settingsPages;
        private Button[] settingsTabs;
        private ScrollViewer settingsContent;
        private int settingsIndex;
        private void SettingsTake(StackPanel root, System.Collections.Generic.List<UIElement> items){
            while(root.Children.Count!=0){
                UIElement item=root.Children[0];root.Children.RemoveAt(0);
                var line=item as StackPanel;
                if(line!=null&&line!=pairingPanel&&line.Orientation==Orientation.Horizontal)SettingsTake(line,items);
                else items.Add(item);
            }
        }
        private void SettingsAdd(StackPanel dest,UIElement element){
            var choice=element as ComboBox;
            if(choice!=null){
                string caption=choice.Header as string;
                if(choice==experiment78)caption="Streaming protocol";
                var row=new Grid{Margin=new Thickness(2,3,12,3),MinHeight=65,Background=ExitBrush(80,60,82,117)};
                row.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(344)});
                row.ColumnDefinitions.Add(new ColumnDefinition());
                var field=ExitText(caption??"Option",21);field.Margin=new Thickness(22,8,12,8);
                row.Children.Add(field);
                choice.Header=null;choice.MinWidth=0;choice.FontSize=21;choice.Margin=new Thickness(4,7,8,7);
                choice.MinHeight=48;choice.HorizontalAlignment=HorizontalAlignment.Stretch;choice.VerticalAlignment=VerticalAlignment.Center;
                choice.Background=ExitBrush(135,15,28,50);choice.BorderThickness=new Thickness(1);choice.BorderBrush=ExitBrush(70,201,222,255);
                Windows.UI.Xaml.Automation.AutomationProperties.SetName(choice,caption??"Option");
                choice.GotFocus+=(_,__)=>{field.Foreground=ExitBrush(255,10,18,32);row.Background=White;};
                choice.LostFocus+=(_,__)=>{field.Foreground=White;row.Background=ExitBrush(80,60,82,117);};
                row.Visibility=choice.Visibility;choice.RegisterPropertyChangedCallback(UIElement.VisibilityProperty,(sender,property)=>row.Visibility=choice.Visibility);
                Grid.SetColumn(choice,1);row.Children.Add(choice);dest.Children.Add(row);return;
            }
            var c=element as Control;
            if(c!=null){c.MinWidth=0;c.HorizontalAlignment=HorizontalAlignment.Stretch;c.Margin=new Thickness(0,2,0,5);c.FontSize=20;}
            var b=element as Button;
            if(b!=null){b.MinHeight=50;b.Background=ExitBrush(142,55,79,116);b.BorderBrush=ExitBrush(90,198,217,245);b.HorizontalContentAlignment=HorizontalAlignment.Left;b.Padding=new Thickness(12,6,12,6);}
            dest.Children.Add(element);
        }
        private Control FirstSettingsControl(Panel p){
            foreach(UIElement item in p.Children){
                if(item.Visibility!=Visibility.Visible)continue;
                var c=item as Control;if(c!=null&&c.IsEnabled&&c.IsTabStop)return c;
                var child=item as Panel;if(child!=null){var first=FirstSettingsControl(child);if(first!=null)return first;}
            }
            return null;
        }
        private void LinkSettingsControls(Panel p,Button tab){
            foreach(UIElement item in p.Children){
                var c=item as Control;if(c!=null)c.XYFocusLeft=tab;
                var child=item as Panel;if(child!=null)LinkSettingsControls(child,tab);
            }
        }
        private void SelectSettingsPage(int index,bool enter){
            if(settingsPages==null||index<0||index>=settingsPages.Length||busy)return;
            // All pages remain constructed. Hide the old panel only after focus
            // has a valid target, and do not rebuild controls or their state.
            settingsIndex=index;
            settingsTabs[index].Focus(FocusState.Programmatic);
            for(int i=0;i<settingsPages.Length;i++){
                settingsPages[i].Visibility=i==index?Visibility.Visible:Visibility.Collapsed;
                tabRefresh[i]();
            }
            settingsContent.ChangeView(null,0,null,true);
            settingsContent.UpdateLayout();
            var first=FirstSettingsControl(settingsPages[index]);
            settingsTabs[index].XYFocusRight=first;
            if(enter&&first!=null)RestoreHomeFocus(first);
        }
        private void BuildSettingsLayout(StackPanel flat){
            var items=new System.Collections.Generic.List<UIElement>();SettingsTake(flat,items);
            settingsPages=new StackPanel[settingsNames.Length];settingsTabs=new Button[settingsNames.Length];
            var nav=new StackPanel{Spacing=7,Margin=new Thickness(0,0,22,0)};
            var heading=ExitText("Settings",44);heading.FontWeight=Windows.UI.Text.FontWeights.Light;
            heading.Margin=new Thickness(15,2,0,23);nav.Children.Add(heading);
            string[] icons={"\uE713","\uE714","\uE767","\uE7FC","\uE80F","\uE9E9","\uE946"};
            var content=new Grid();
            for(int i=0;i<settingsNames.Length;i++){
                int index=i;
                var tab=PersonalButton(settingsNames[i],icons[i],308,i);
                tab.HorizontalAlignment=HorizontalAlignment.Left;
                tab.Click+=(_,__)=>SelectSettingsPage(index,true);settingsTabs[i]=tab;nav.Children.Add(tab);
                var page=new StackPanel{Spacing=4,Margin=new Thickness(2,0,12,12),Visibility=i==0?Visibility.Visible:Visibility.Collapsed};
                var title=ExitText(settingsNames[i],36);title.FontWeight=Windows.UI.Text.FontWeights.Light;
                title.Margin=new Thickness(3,0,0,12);page.Children.Add(title);settingsPages[i]=page;content.Children.Add(page);
            }
            for(int i=0;i<settingsTabs.Length;i++){
                if(i>0)settingsTabs[i].XYFocusUp=settingsTabs[i-1];
                if(i+1<settingsTabs.Length)settingsTabs[i].XYFocusDown=settingsTabs[i+1];
            }
            // Route every existing element; anything not explicitly recognized
            // is retained in Advanced rather than silently dropping a control.
            var route=new System.Collections.Generic.Dictionary<UIElement,int>();
            UIElement[][] groups={
                new UIElement[]{savedStatus,pairingPanel,result},
                new UIElement[]{codecChoice,bitrateMode,bitrateChoice,experiment78,bitrateInfo,renderChoice,outputInfo,effectChoice,sharpChoice,pacingChoice},
                new UIElement[]{audioMode65,audioBufferChoice,adaptiveLow},
                new UIElement[]{hapMode,hapStrength,hapDetail,hapTrigger,hapStatus,hapTestButton,fastInput,fastHaptics,padStatus},
                new UIElement[]{haEnabled,haUrl,haTest,haStatus},
                new UIElement[]{textureChoice,optChoice,pipelineChoice,reuseGpu,videoWake,labVideo77,labNet77,labBudget77,presentationProbe,hudStyle,qpCapture,qpStatus,probeButton,probeText,benchButton,bench12Button,decodeButton,hdrColorButton,benchText,refreshVideo,resetVideo,streamStatus},
                new UIElement[]{coreStatus}
            };
            for(int i=0;i<groups.Length;i++)foreach(var item in groups[i])route.Add(item,i);
            // Keep the original text and help; move only the redundant page title.
            foreach(var item in items){
                var label=item as TextBlock;int index;
                if(route.TryGetValue(item,out index))SettingsAdd(settingsPages[index],item);
                else if(label!=null&&label.Text=="Settings")continue;
                else if(label!=null&&label.Text=="Controller haptics")SettingsAdd(settingsPages[3],item);
                else if(label!=null&&(label.Text=="Home Assistant"||label.Text.StartsWith("Test sends the real start POST")))SettingsAdd(settingsPages[4],item);
                else SettingsAdd(settingsPages[5],item);
            }
            settingsPages[6].Children.Insert(1,Text("Chiaki Pace",19));
            settingsPages[6].Children.Insert(2,Text("Version 1.0 P1  ·  Xbox UWP  ·  Chiaki-ng",15,true));
            settingsPages[6].Children.Add(Text("Chiaki-ng: https://github.com/chiaki-ng/chiaki-ng",14,true));
            var layout=new Grid();layout.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(360)});layout.ColumnDefinitions.Add(new ColumnDefinition());
            layout.Children.Add(nav);
            settingsContent=new ScrollViewer{Content=content,IsTabStop=false,Height=544,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollMode=ScrollMode.Enabled,HorizontalScrollMode=ScrollMode.Disabled};
            var pane=new Border{Background=ExitBrush(150,14,27,49),CornerRadius=new CornerRadius(24),BorderBrush=ExitBrush(54,176,208,255),
                BorderThickness=new Thickness(1),Padding=new Thickness(24,20,12,20),Child=settingsContent};
            Grid.SetColumn(pane,1);layout.Children.Add(pane);flat.Children.Add(layout);
            for(int i=0;i<settingsPages.Length;i++)LinkSettingsControls(settingsPages[i],settingsTabs[i]);
        }
        private bool SettingsDropdownOpen(){
            foreach(var c in new[]{bitrateMode,bitrateChoice,experiment78,renderChoice,textureChoice,codecChoice,pacingChoice,audioMode65,audioBufferChoice,adaptiveLow,effectChoice,sharpChoice,optChoice,pipelineChoice,hapMode,hapStrength,hapDetail,hapTrigger,hudStyle})if(c!=null&&c.IsDropDownOpen)return true;
            return false;
        }
        private bool FocusInsideSettingsPage(){
            if(settingsPages==null)return false;
            DependencyObject current=Windows.UI.Xaml.Input.FocusManager.GetFocusedElement() as DependencyObject;
            while(current!=null){if(current==settingsPages[settingsIndex])return true;current=VisualTreeHelper.GetParent(current);}
            return false;
        }

        private Border statusDot, shade;
        private TextBlock wallClock, mainLabel;
        private Button PersonalButton(string name,string glyph,double width,int nav=-1){
            bool tab=nav>=0;
            double h=tab?62:76;
            var line=new StackPanel{Orientation=Orientation.Horizontal,Spacing=15,VerticalAlignment=VerticalAlignment.Center,
                HorizontalAlignment=tab?HorizontalAlignment.Left:HorizontalAlignment.Center,Margin=tab?new Thickness(20,0,0,0):new Thickness(0)};
            var icon=ExitText(glyph,tab?22:27);icon.FontFamily=new FontFamily("Segoe MDL2 Assets");
            if(glyph.Length>0)line.Children.Add(icon);
            var label=ExitText(name,tab?23:25);
            if(name.Length>0)line.Children.Add(label);
            if(name=="Local Connect"){mainLabel=label;label.FontWeight=Windows.UI.Text.FontWeights.SemiBold;}
            var fill=new Border{Child=line,CornerRadius=new CornerRadius(h/2-5)};
            var ring=new Border{Child=fill,CornerRadius=new CornerRadius(h/2),BorderThickness=new Thickness(2),Padding=new Thickness(3)};
            var button=new Button{Width=width,Height=h,Content=ring,Padding=new Thickness(0),BorderThickness=new Thickness(0),
                HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Stretch,
                Background=ExitBrush(0,0,0,0),UseSystemFocusVisuals=false,RequiresPointer=RequiresPointer.Never};
            Action refresh=()=>{
                bool on=button.FocusState!=FocusState.Unfocused;
                bool selected=tab&&nav==settingsIndex;
                fill.Background=on?White:selected?ExitBrush(96,148,186,245):tab?ExitBrush(0,0,0,0):ExitBrush(94,69,90,124);
                ring.BorderBrush=on?White:ExitBrush(0,0,0,0);
                label.Foreground=icon.Foreground=on?ExitBrush(255,10,18,32):White;
            };
            button.GotFocus+=(_,__)=>refresh();button.LostFocus+=(_,__)=>refresh();
            if(tab)tabRefresh[nav]=refresh;
            Windows.UI.Xaml.Automation.AutomationProperties.SetName(button,name);
            refresh();return button;
        }
        private readonly Action[] tabRefresh=new Action[7];
        private void BuildHome(Grid outer,StackPanel settings){
            settingsSection=settings;settingsOpen=false;settingsSection.Visibility=Visibility.Collapsed;
            var art=new Windows.UI.Xaml.Controls.Image{Stretch=Stretch.UniformToFill,IsHitTestVisible=false};
            var bitmap=new Windows.UI.Xaml.Media.Imaging.BitmapImage{DecodePixelWidth=3840};
            bitmap.UriSource=new Uri("ms-appx:///personal-scene.png");art.Source=bitmap;
            outer.Background=ExitBrush(255,10,18,33);
            outer.Children.Add(art);
            shade=new Border{Background=ExitBrush(214,7,15,31),Visibility=Visibility.Collapsed,IsHitTestVisible=false};
            outer.Children.Add(shade);
            var top=new Grid{Margin=new Thickness(66,24,65,0),VerticalAlignment=VerticalAlignment.Top,Height=80};
            var brand=new StackPanel{Orientation=Orientation.Horizontal,Spacing=16,HorizontalAlignment=HorizontalAlignment.Left,VerticalAlignment=VerticalAlignment.Center};
            var mark=BrandImage("chiaki-wordmark.png");mark.Width=139;mark.Height=37;brand.Children.Add(mark);
            var edition=ExitText("Pace",36);edition.FontWeight=Windows.UI.Text.FontWeights.Light;brand.Children.Add(edition);
            top.Children.Add(brand);
            var actions=new StackPanel{Orientation=Orientation.Horizontal,Spacing=18,HorizontalAlignment=HorizontalAlignment.Right};
            settingsButton=PersonalButton("","\uE713",76);
            Windows.UI.Xaml.Automation.AutomationProperties.SetName(settingsButton,"Settings");
            ToolTipService.SetToolTip(settingsButton,"Settings");
            settingsButton.Click+=(_,__)=>{if(!busy)OpenSettings();};
            settingsBack=PersonalButton("Back","\uE72B",162);
            settingsBack.Visibility=Visibility.Collapsed;settingsBack.Click+=(_,__)=>{if(!busy)CloseSettings();};
            actions.Children.Add(settingsButton);actions.Children.Add(settingsBack);
            wallClock=ExitText(DateTime.Now.ToString("HH:mm"),31);wallClock.FontWeight=Windows.UI.Text.FontWeights.Light;actions.Children.Add(wallClock);
            top.Children.Add(actions);outer.Children.Add(top);
            homeSection=new StackPanel{Margin=new Thickness(72,212,0,0),Width=760,HorizontalAlignment=HorizontalAlignment.Left,VerticalAlignment=VerticalAlignment.Top};
            var status=new StackPanel{Orientation=Orientation.Horizontal,Spacing=16};
            statusDot=new Border{Height=15,Width=15,CornerRadius=new CornerRadius(8),VerticalAlignment=VerticalAlignment.Center,Background=Muted};
            hostState=ExitText("Checking…",27);status.Children.Add(statusDot);status.Children.Add(hostState);homeSection.Children.Add(status);
            hostName=ExitText("PlayStation 5 Pro",78);hostName.FontWeight=Windows.UI.Text.FontWeights.Light;
            hostName.Margin=new Thickness(-4,15,0,12);homeSection.Children.Add(hostName);
            hostProfile=ExitText("",23);homeSection.Children.Add(hostProfile);
            hostMenu=new StackPanel{Orientation=Orientation.Horizontal,Spacing=14,Margin=new Thickness(-4,50,0,0)};
            connect=PersonalButton("Local Connect","\uE768",310);consoleCard=connect;
            disconnect=PersonalButton("Disconnect","",215);restButton=PersonalButton("","\uE7E8",76);
            Windows.UI.Xaml.Automation.AutomationProperties.SetName(restButton,"Put into Rest Mode");
            ToolTipService.SetToolTip(restButton,"Put into Rest Mode");
            connect.Click+=(_,e)=>{if(!hasSaved){if(!busy)OpenSettings();}else ConnectClicked(connect,e);};
            disconnect.Click+=DisconnectClicked;restButton.Click+=RestClicked;
            videoShow=PersonalButton("Resume game","\uE768",273);videoShow.Click+=(_,__)=>ShowVideo();
            foreach(var b in new[]{connect,videoShow,disconnect,restButton}){b.XYFocusUp=settingsButton;hostMenu.Children.Add(b);}
            homeSection.Children.Add(hostMenu);
            homeMessage=Text("",18);homeMessage.Width=590;homeMessage.HorizontalAlignment=HorizontalAlignment.Left;
            homeMessage.MaxLines=3;homeMessage.TextTrimming=TextTrimming.CharacterEllipsis;homeMessage.Margin=new Thickness(0,14,0,0);homeSection.Children.Add(homeMessage);
            disconnect.Visibility=videoShow.Visibility=restButton.Visibility=Visibility.Collapsed;
            outer.Children.Add(homeSection);
            settingsSection.Margin=new Thickness(66,130,66,0);settingsSection.VerticalAlignment=VerticalAlignment.Top;
            outer.Children.Add(settingsSection);
            var bottom=new Grid{Margin=new Thickness(68,0,68,38),VerticalAlignment=VerticalAlignment.Bottom};
            var version=ExitText("Version 1.0 P1",20);version.HorizontalAlignment=HorizontalAlignment.Left;bottom.Children.Add(version);
            var keys=new StackPanel{Orientation=Orientation.Horizontal,Spacing=12,HorizontalAlignment=HorizontalAlignment.Right};
            foreach(string k in new[]{"A","B"}){
                var t=ExitText(k,18);t.HorizontalAlignment=HorizontalAlignment.Center;
                keys.Children.Add(new Border{Width=32,Height=32,BorderThickness=new Thickness(1.6),BorderBrush=White,CornerRadius=new CornerRadius(16),Child=t});
                var caption=ExitText(k=="A"?"Select":"Back",20);caption.Margin=new Thickness(0,0,k=="A"?19:0,0);keys.Children.Add(caption);
            }
            bottom.Children.Add(keys);outer.Children.Add(bottom);
            settingsTabs[0].XYFocusUp=settingsBack;settingsBack.XYFocusDown=settingsTabs[0];
            outer.KeyDown+=(_,e)=>{if(e.Key==Windows.System.VirtualKey.GamepadB&&HomeBack())e.Handled=true;};
        }
        private void OpenHostMenu(){PaintHome();RestoreHomeFocus(active?disconnect:connect);}
        private void CloseHostMenu(){PaintHome();RestoreHomeFocus(active?disconnect:connect);}
        private void OpenSettings(){
            settingsOpen=true;homeSection.Visibility=settingsButton.Visibility=Visibility.Collapsed;
            shade.Visibility=settingsBack.Visibility=settingsSection.Visibility=Visibility.Visible;
            settingsSection.UpdateLayout();SelectSettingsPage(hasSaved?settingsIndex:0,false);RestoreHomeFocus(settingsTabs[settingsIndex]);
        }
        private void CloseSettings(){
            settingsOpen=false;settingsSection.Visibility=settingsBack.Visibility=shade.Visibility=Visibility.Collapsed;
            homeSection.Visibility=settingsButton.Visibility=Visibility.Visible;PaintHome();
            RestoreHomeFocus(active?(gpuActive?videoShow:disconnect):connect);lastProbe=0;RefreshHostStatus();
        }
        private ContentDialog homeDialog;
        private long lastHomeBack;
        private bool HomeBack(){
            if(homeView==null||homeView.Visibility!=Visibility.Visible)return false;
            long now=InputNow();if(lastHomeBack!=0&&InputMs(lastHomeBack,now)<180)return true;lastHomeBack=now;
            if(homeDialog!=null){homeDialog.Hide();return true;}
            if(homeConfirm)return true;
            if(busy)return true;
            if(settingsOpen){if(SettingsDropdownOpen())return false;if(FocusInsideSettingsPage()){RestoreHomeFocus(settingsTabs[settingsIndex]);return true;}CloseSettings();return true;}
            if(!busy)RestoreHomeFocus(active?(gpuActive?videoShow:disconnect):connect);
            return true;
        }
        private async Task<bool> ConfirmHome(string title,string message,Control origin){
            bool accepted=false;
            var content=new StackPanel{Spacing=12};content.Children.Add(Text(message,16,true));
            var row=new Grid();row.ColumnDefinitions.Add(new ColumnDefinition());row.ColumnDefinitions.Add(new ColumnDefinition());
            var no=HomeButton("No");var yes=HomeButton("Confirm");no.MinWidth=yes.MinWidth=100;
            no.HorizontalContentAlignment=yes.HorizontalContentAlignment=HorizontalAlignment.Center;
            no.Margin=new Thickness(0,0,5,0);yes.Margin=new Thickness(5,0,0,0);
            Grid.SetColumn(yes,1);row.Children.Add(no);row.Children.Add(yes);content.Children.Add(row);
            var dialog=new ContentDialog{Title=title,Content=content,RequestedTheme=ElementTheme.Dark,RequiresPointer=RequiresPointer.Never};
            if(origin==restButton){dialog.CornerRadius=new CornerRadius(28);dialog.Resources["ContentDialogCornerRadius"]=new CornerRadius(28);}
            no.XYFocusRight=yes;yes.XYFocusLeft=no;
            no.Click+=(_,__)=>dialog.Hide();yes.Click+=(_,__)=>{accepted=true;dialog.Hide();};
            dialog.Opened+=(_,__)=>no.Focus(FocusState.Programmatic);
            dialog.KeyDown+=(_,e)=>{if(e.Key==Windows.System.VirtualKey.GamepadB||e.Key==Windows.System.VirtualKey.Escape){e.Handled=true;lastHomeBack=InputNow();dialog.Hide();}};
            homeDialog=dialog;
            try{await dialog.ShowAsync();return accepted;}
            catch(Exception ex){result.Text="Confirmation unavailable: "+Error(ex);return false;}
            finally{homeDialog=null;RestoreHomeFocus(origin);}
        }
        private async void RestClicked(object sender,RoutedEventArgs e){
            if(!CanRestHome()||homeConfirm)return;
            homeConfirm=true;bool yes=false;try{yes=await ConfirmHome("Put into Rest Mode?","Your PS5 will enter rest mode.",restButton);}finally{homeConfirm=false;}
            if(!yes||!CanRestHome())return;
            streamOperation=active?DisconnectAsync(true):RestIdleAsync();await streamOperation;
        }
        private bool homeConfirm;
        private async Task CleanupEndedAsync(string reason){
            await DisconnectAsync();
            if(!active){result.Text=reason+". Select Local Connect to retry.";PaintHome();if(!settingsOpen&&!suspended)OpenHostMenu();}
        }

        private async Task RestIdleAsync(){
            busy=true;restOnly=true;probeEpoch++;UpdateButtons();byte[] record=null;bool started=false;
            string message="Rest request not sent.";
            try{
                string host=savedHost;result.Text="Checking PS5 before rest mode…";PaintHome();
                if(await DiscoverTwice(host)!=1||suspended){powerState=0;message="PS5 is not confirmed ready. No wake or rest request sent.";return;}
                var encrypted=(string)ApplicationData.Current.LocalSettings.Values[StoreKey];
                var plain=await new DataProtectionProvider().UnprotectAsync(CryptographicBuffer.DecodeFromBase64String(encrypted));
                var fields=CryptographicBuffer.ConvertBinaryToString(BinaryStringEncoding.Utf8,plain).Split('|');
                if(fields.Length!=4||fields[0]!="1"||fields[1]!=host)throw new FormatException();
                record=Convert.FromBase64String(fields[3]);if(record.Length!=PairBytes||BitConverter.ToUInt32(record,0)!=1000100)throw new FormatException();
                if(suspended)return;
                if(await DiscoverOnce(host)!=1||suspended){message="PS5 is no longer confirmed ready. No rest request sent.";return;}
                result.Text="Opening temporary control session…";PaintHome();
                if(chiaki_uwp_lab_config(0,0,16,0)!=0)throw new InvalidOperationException("Session still active.");
                int rc=await Task.Run(()=>chiaki_uwp_stream_start(Encoding.ASCII.GetBytes(host+"\0"),record,record.Length,5000,0,0,128));
                if(rc!=0){message="Temporary session start failed: "+rc;return;}
                started=true;active=true;ownedSessionState=1;
                var state=new byte[13*8];var clock=System.Diagnostics.Stopwatch.StartNew();
                while(!suspended&&clock.ElapsedMilliseconds<15000){
                    if(chiaki_uwp_stream_stats(state,state.Length)==0){ulong status=BitConverter.ToUInt64(state,0);
                        if(status==2){message=(await RequestConsoleSleep()).Trim();break;}
                        if(status==3||status==4){message="Temporary session not ready; rest request not sent.";break;}}
                    await Task.Delay(100);
                }
            }catch(Exception ex){message="Rest mode error: "+Error(ex);}
            finally{
                if(record!=null)Array.Clear(record,0,record.Length);
                if(started){try{int rc=await Task.Run(()=>chiaki_uwp_stream_stop());if(rc==0){active=false;ownedSessionState=0;}else message+=" Cleanup failed: "+rc+"; use Disconnect.";}catch(Exception ex){message+=" Cleanup error: "+Error(ex);}}
                powerState=0;lastProbe=0;result.Text=message;restOnly=false;busy=false;autoCleanupAttempted=active;UpdateButtons();RestoreHomeFocus(restButton);RefreshHostStatus();
            }
        }

        private async void ConnectClicked(object sender, RoutedEventArgs e)
        {
            if (!CanConnectHome()||homeConfirm) return;
            streamOperation = ConnectAsync();
            await streamOperation;
        }
        private async Task ConnectAsync()
        {
            busy = true; probeEpoch++; UpdateButtons();
            byte[] record = null;
            try {
                var encrypted = (string)ApplicationData.Current.LocalSettings.Values[StoreKey];
                var plain = await new DataProtectionProvider().UnprotectAsync(CryptographicBuffer.DecodeFromBase64String(encrypted));
                var fields = CryptographicBuffer.ConvertBinaryToString(BinaryStringEncoding.Utf8, plain).Split('|');
                string host;
                if (fields.Length != 4 || fields[0] != "1" || !IPv4(fields[1], out host)) throw new FormatException();
                record = Convert.FromBase64String(fields[3]);
                if (record.Length != PairBytes || BitConverter.ToUInt32(record, 0) != 1000100) throw new FormatException();
                if (suspended) return;
                requestedMbps=SelectedMbps();
                int mode78=experiment78.SelectedIndex;
                if(mode78<0 || mode78>1){result.Text="Select a protocol.";return;}
                int flags78=32|(mode78==1?64:0);
                result.Text="Checking PS5 status…";PaintHome();
                int initial=await DiscoverTwice(host);powerState=initial;
                if(suspended)return;
                if(haEnabled.IsOn){result.Text="Notifying Home Assistant…";PaintHome();await NotifyHaBeforeConnectAsync();if(suspended)return;}
                int current=initial;
                {int check=await DiscoverOnce(host);if(check!=0)current=check;}
                if(suspended)return;
                if(current!=1){
                    result.Text="Waking PS5…";PaintHome();
                    int wake=await Task.Run(()=>chiaki_uwp_wake(Encoding.ASCII.GetBytes(host+"\0"),record,record.Length));
                    if(wake!=0&&current==2){result.Text="Wake request failed: "+wake;return;}
                    var wait=System.Diagnostics.Stopwatch.StartNew();bool standby=current==2;
                    while(!suspended&&wait.ElapsedMilliseconds<(standby?60000:12000)){
                        int state=await DiscoverOnce(host);if(state==1){current=1;break;}if(state==2){standby=true;current=2;}
                        result.Text="Waiting for PS5… "+(wait.ElapsedMilliseconds/1000)+"s";PaintHome();await Task.Delay(350);
                    }
                    if(suspended)return;
                    if(current!=1&&standby){result.Text="PS5 did not report ready. Try Local Connect again.";return;}
                    if(current!=1){result.Text="Discovery unavailable; trying saved address…";PaintHome();}
                }
                powerState=current==1?1:0;
                requestedMinBandwidth=false; requestedHint=false;
                requestedFixed=bitrateMode.SelectedIndex==1; requestedCodec=codecChoice.SelectedIndex;
                activeEffect=effectChoice.SelectedIndex;activeSharp=sharpChoice.SelectedIndex;activeOpt=pipelineChoice.SelectedIndex==9?268:pipelineChoice.SelectedIndex==10?524:pipelineChoice.SelectedIndex==11?1036:pipelineChoice.SelectedIndex==6?76:pipelineChoice.SelectedIndex==7?140:pipelineChoice.SelectedIndex==8?204:optChoice.SelectedIndex+(pipelineChoice.SelectedIndex==4?28:pipelineChoice.SelectedIndex==5?44:4*pipelineChoice.SelectedIndex);
                if(requestedCodec==2)await EnableHdrMode();else {await RestoreHdrMode();hdrStatus="SDR";}
                if(suspended)return;
                int targetKbps=requestedMbps*1000;
                chiaki78_hud(hudEnabled?1:0);
                result.Text = "Connecting to saved PS5 " + host + " (1080p60 "+CodecLabel()+", "+(requestedMbps+" Mbps "+((requestedFixed?"fixed target":"adaptive target")+(requestedHint?" + start hint":"")))+")";
                streamStatus.Text = "Starting session...";
                previousTime = rate = sampleRate = averageRate = peakRate = 0;
                ResetTraffic();netStatsOk=false;rxWindowStarted=false;Array.Clear(netStats,0,netStats.Length);netWindow.Clear();tenRate=sixtyRate=-1;
                previousBytes = previousSamples = 0;
                streamClock.Restart();ResetInputMetrics();
                int hapticMode=hapMode.SelectedIndex;Array.Clear(hapStats,0,hapStats.Length);hapError="";hapPollLast=hapPollCount=0;hapPollSum=hapPollMax=0;
                PrepareLab77();
                PrepareQpCapture();
                int rc = await Task.Run(() => chiaki_uwp_stream_start(Encoding.ASCII.GetBytes(host + "\0"), record, record.Length,targetKbps,requestedCodec,hapticMode,(requestedFixed?1:0)|flags78));
                if (rc != 0) { result.Text=streamStatus.Text = "Session start failed: " + rc; return; }
                active = true;ownedSessionState=1;autoCleanupAttempted=false;
                result.Text = "Session started. Opening native D3D11VA and stereo audio.";
                try { StartVideo(); await StartAudio(); } catch(Exception ex) { videoError="Video setup error: "+Error(ex); StopVideo(); result.Text=videoError; }
                PollStream();
            } catch (Exception ex) { result.Text=streamStatus.Text = "Connect error: " + Error(ex); }
            finally {
                if (record != null) Array.Clear(record, 0, record.Length);
                if(!active&&qpArmed){chiaki_uwp_qp_discard();qpArmed=false;qpStatus.Text="Capture cancelled: no active session.";}
                if(!active || !gpuActive)await RestoreHdrMode();
                busy = false; UpdateButtons();
                lastProbe=0; if(active)RestoreHomeFocus(disconnect);else RestoreHomeFocus(connect);RefreshHostStatus();
            }
        }
        private async void DisconnectClicked(object sender, RoutedEventArgs e)
        {
            if (!CanDisconnectHome()||homeConfirm) return;
            homeConfirm=true;bool yes=false;try{yes=await ConfirmHome("Disconnect?","End the session? Your PS5 will remain on.",disconnect);}finally{homeConfirm=false;}
            if(!yes||!CanDisconnectHome())return;
            streamOperation = DisconnectAsync();
            await streamOperation;
        }
        private async Task DisconnectAsync(bool sleepPs5=false)
        {
            if (!active) return;
            busy = true; UpdateButtons();
            try {
                CloseExitMenu(); NeutralPad(); StopHaptics();
                string sleepStatus="";
                if(sleepPs5){
                    result.Text="Requesting PS5 rest mode...";
                    try{sleepStatus=await RequestConsoleSleep();}catch(Exception ex){sleepStatus=" PS5 rest request error: "+Error(ex);}
                }
                result.Text = "Stopping session...";
                StopVideo();
                int rc = await Task.Run(() => chiaki_uwp_stream_stop());
                if (rc != 0) { result.Text = "Session cleanup failed: " + rc + ". Retry Disconnect or close app."; return; }
                active = false;
                PollStream(true);
                result.Text = "Session closed. Saved pairing retained."+sleepStatus;
                result.Text += await SaveQpCaptureAsync();
                await RestoreHdrMode();
            } catch (Exception ex) { result.Text = "Disconnect error: " + Error(ex); }
            finally {
                busy = false; UpdateButtons();
                powerState=0;lastProbe=0;if(!active){ownedSessionState=0;if(!settingsOpen)CloseHostMenu();else RestoreHomeFocus(settingsBack);}else RestoreHomeFocus(disconnect);RefreshHostStatus();
            }
        }
        private void PollStream(bool final = false)
        {
            if (!active && !final) return;
            try {
                if (chiaki_uwp_stream_stats(streamStats, streamStats.Length) != 0) return;
                ulong[] v = new ulong[13];
                for (int i = 0; i < v.Length; ++i) v[i] = BitConverter.ToUInt64(streamStats, i * 8);
                ownedSessionState=v[0];
                // Still observe disconnects, PIN requests and startup without HUD.
                if(!final && !hudEnabled && !qpArmed && v[0]==2 && gpuActive && videoRoot.Visibility==Visibility.Visible)return;
                double now = streamClock.Elapsed.TotalSeconds;
                double dt = now - previousTime;
                // Only measure real video arrival time, not discovery/handshake.
                // Native snapshot is internally consistent under probe_lock.
                if(!rxWindowStarted && v[2]>0){
                    rxWindowStarted=true;previousTime=now;previousBytes=v[3];previousSamples=v[2];
                    PollTraffic();netWindow.Add(new System.Collections.Generic.KeyValuePair<double,ulong>(now,v[3]));
                    netStatsOk=chiaki_uwp_network_stats(netStats,netStats.Length)==0;
                } else if (rxWindowStarted && dt >= 1.0 && v[3]>=previousBytes && v[2]>=previousSamples) {
                    rate = (v[3] - previousBytes) * 8.0 / dt / 1000000.0;
                    sampleRate = (v[2] - previousSamples) / dt;
                    peakRate=Math.Max(peakRate,rate);PollTraffic();
                    netStatsOk=chiaki_uwp_network_stats(netStats,netStats.Length)==0;
                    if(netStatsOk && netStats[15]>=1000 && netStats[16]>=netStats[17])
                        averageRate=(netStats[16]-netStats[17])*8.0/(netStats[15]/1000.0)/1000000.0;
                    netWindow.Add(new System.Collections.Generic.KeyValuePair<double,ulong>(now,v[3]));
                    while(netWindow.Count>1&&netWindow[1].Key<=now-60)netWindow.RemoveAt(0);
                    double span=now-netWindow[0].Key;
                    sixtyRate=span>=59.5&&v[3]>=netWindow[0].Value?(v[3]-netWindow[0].Value)*8.0/span/1000000.0:-1;
                    int tenIndex=0;while(tenIndex+1<netWindow.Count&&netWindow[tenIndex+1].Key<=now-10)++tenIndex;
                    var tenStart=netWindow[tenIndex];double tenSpan=now-tenStart.Key;
                    tenRate=tenSpan>=9.5&&v[3]>=tenStart.Value?(v[3]-tenStart.Value)*8.0/tenSpan/1000000.0:-1;
                    previousTime = now; previousBytes = v[3]; previousSamples = v[2];
                }
                string[] reasons = {"Unknown", "Stopped", "Session request error", "Session refused", "PS5 already in use", "Remote Play crash", "Version mismatch", "Control error", "Control failed", "Control refused", "Stream error", "Remote disconnected", "Remote shutdown", "PSN registration failed"};
                string[] stages = {"Idle", "Session request", "Control", "Network test", "Media connection"};
                string state = v[0] == 2 ? "CONNECTED" : v[0] == 3 ? "PS5 login PIN requested (not pairing PIN): disconnect and sign in on PS5" : v[0] == 4 ? "ENDED: " + (v[1] < (ulong)reasons.Length ? reasons[(int)v[1]] : "Unknown") + " (" + v[1] + ")" : "CONNECTING";
                streamStatus.Text = state + " | " + stages[(int)Math.Min(v[12], 4UL)] + "\n"
                    + $"Video samples: {v[2]} | {sampleRate:F1}/s | {rate:F2} Mbps | {v[3]/1048576.0:F2} MiB\n"
                    + $"Lost frames: {v[4]} | Recovered samples: {v[5]}\n"
                    + $"Opus frames: {v[6]} | {v[7]/1024.0:F1} KiB | {v[8]} Hz / {v[9]} ch\n"
                    + $"Warnings: {v[10]} | Errors: {v[11]}";
                streamStatus.Foreground = new SolidColorBrush(v[0] == 2 && v[2] > 0 && v[6] > 0 ? Colors.LightGreen : Colors.White);
                if (v[0] == 4 && active && !busy && !autoCleanupAttempted) { autoCleanupAttempted=true;streamOperation=CleanupEndedAsync(state+" "+SessionNote78()); }
            } catch (Exception ex) { streamStatus.Text = "Stats error: " + Error(ex); }
        }
        private async void OnSuspend(object sender, Windows.ApplicationModel.SuspendingEventArgs e)
        {
            displayRequest.RequestRelease();
            suspended = true;StopFastInput();inputLast=0;CloseExitMenu();CancelHapticTest();
            var deferral = e.SuspendingOperation.GetDeferral();
            try { await streamOperation; if (active) await DisconnectAsync(); }
            finally { deferral.Complete(); }
        }

        private Task<int> initialization;
        private static readonly SolidColorBrush White = new SolidColorBrush(Colors.White);
        private static readonly SolidColorBrush Muted = new SolidColorBrush(Color.FromArgb(255, 173, 185, 202));

        private readonly Windows.System.Display.DisplayRequest displayRequest;

        public App()
        {
            RequiresPointerMode = ApplicationRequiresPointerMode.WhenRequested; Suspending += OnSuspend; Resuming += (_, __) => { suspended = false; displayRequest.RequestActive(); };
            displayRequest = new Windows.System.Display.DisplayRequest();
        }

        [DllImport("chiaki_uwp_probe.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)]
        private static extern int chiaki_uwp_probe_init();
        [DllImport("chiaki_uwp_probe.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)]
        private static extern int chiaki_uwp_pair([In] byte[] host, [In] byte[] accountId, int accountLen,
            uint pinCode, [Out] byte[] output, int outputLen, [Out] byte[] logs, int logLen);

        private TextBlock Text(string value, double size, bool muted = false)
        {
            return new TextBlock { Text = value, FontSize = size, Foreground = muted ? Muted : White,
                TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 3, 0, 3) };
        }
        private TextBox Field(string header, string placeholder, int max)
        {
            return new TextBox { Header = header, PlaceholderText = placeholder, MaxLength = max,
                FontSize = 22, Margin = new Thickness(0, 2, 0, 8) };
        }
        protected override async void OnLaunched(LaunchActivatedEventArgs args)
        {
            if (Window.Current.Content != null) { Window.Current.Activate(); return; }
            var outer=new Grid{Width=1440,Height=810,RequestedTheme=ElementTheme.Dark};
            var panel=new StackPanel();
            panel.Children.Add(Text("Settings",28));
            coreStatus=Text("Chiaki Core: initializing…",16);panel.Children.Add(coreStatus);
            savedStatus=Text("Saved console: checking…",16);panel.Children.Add(savedStatus);
            BuildQuality(panel);BuildHudSettings(panel);BuildQpCapture(panel);
            BuildHaptics(panel);
            BuildHomeAssistant(panel);
            refreshVideo=new Button {Content="Refresh video (IDR)",FontSize=18,IsEnabled=false};
            refreshVideo.Click+=(_,__)=>{if(gpuActive && active && videoFeed!=null){int rc=chiaki_uwp_video_recover(videoFeed.Generation);result.Text=rc==0?"Requested video recovery; waiting for keyframe.":"Recovery request failed: "+rc;ShowVideo();}};
            panel.Children.Add(refreshVideo);
            resetVideo=new Button {Content="Reset video decoder",FontSize=18,IsEnabled=false};
            resetVideo.Click+=(_,__)=>{
                if(!active || busy)return;
                try{
                    StopVideo(true);
                    int rc=chiaki_uwp_video_recover(chiaki_uwp_video_generation());
                    if(rc!=0)throw new InvalidOperationException("Recovery request failed: "+rc);
                    StartVideo(true); result.Text="Decoder recreated; waiting for new random-access frame.";
                }catch(Exception ex){videoError="Decoder reset: "+Error(ex);StopVideo(true);result.Text=videoError;}
                UpdateButtons();
            };
            panel.Children.Add(resetVideo);
            streamStatus = Text("Idle - video, audio and controller test", 15); panel.Children.Add(streamStatus);
            result = Text("Connect saved console or pair below.", 19); panel.Children.Add(result);
            pairingPanel=new StackPanel(); panel.Children.Add(pairingPanel);
            ip = Field("PS5 IPv4 address", "192.168.1.100", 15); pairingPanel.Children.Add(ip);
            account = Field("PSN Account ID (Base64 or decimal)", "8-byte account ID, not PSN username", 24); pairingPanel.Children.Add(account);
            pin = Field("Remote Play PIN (8 digits)", "Settings > System > Remote Play > Link Device", 8); pairingPanel.Children.Add(pin);
            var buttons = new StackPanel { Orientation = Orientation.Horizontal };
            pair = new Button { Content = "Pair PS5", FontSize = 22, MinWidth = 190, IsEnabled = false, Margin = new Thickness(0, 5, 16, 5) };
            forget = new Button { Content = "Forget saved console", FontSize = 20, IsEnabled = false };
            pair.Click += PairClicked;
            forget.Click += ForgetClicked;
            buttons.Children.Add(pair); buttons.Children.Add(forget); pairingPanel.Children.Add(buttons);
            
            padStatus = Text("Gamepad: checking...", 16, true); panel.Children.Add(padStatus);
            BuildSettingsLayout(panel);BuildHome(outer,panel);
            var canvas=new Viewbox{Child=outer,Stretch=Stretch.Uniform,HorizontalAlignment=HorizontalAlignment.Stretch,VerticalAlignment=VerticalAlignment.Stretch};
            var scroll=new ScrollViewer{Content=canvas,RequestedTheme=ElementTheme.Dark,IsTabStop=false,
                HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Stretch,
                HorizontalScrollMode=ScrollMode.Disabled,VerticalScrollMode=ScrollMode.Disabled,ZoomMode=ZoomMode.Disabled,
                HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Disabled};
            BuildVideoView(scroll);Window.Current.Activate();RestoreHomeFocus(consoleCard);
            displayRequest.RequestActive();
            Windows.UI.Core.SystemNavigationManager.GetForCurrentView().BackRequested+=(_,e)=> { if(active&&videoRoot.Visibility==Visibility.Visible)e.Handled=true;else if(HomeBack())e.Handled=true; };
            Window.Current.Activated+=(_,e)=> { windowActive=e.WindowActivationState!=Windows.UI.Core.CoreWindowActivationState.Deactivated; if(!windowActive){StopFastInput();inputLast=0;CloseExitMenu();CancelHapticTest();NeutralPad();ResetChord();} };
            inputTimer=new DispatcherTimer { Interval=TimeSpan.FromMilliseconds(8) };
            inputTimer.Tick+=(_,__)=>InputTick(); inputTimer.Start();
            hapTimer=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(10)};
            hapTimer.Tick+=(_,__)=>{
                if(fastHaptics==null||fastHaptics.IsChecked!=true||!CanFastInput()||inputPump==null||lastFastHaptic==0||InputMs(lastFastHaptic,InputNow())>24)PollHaptics();
            };hapTimer.Start();
            timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(250) };
            timer.Tick += (_, __) => { if(!gpuActive || videoRoot.Visibility!=Visibility.Visible)RefreshPad(); if(!restOnly)PollStream(); PollVideo(); if(homeView.Visibility==Visibility.Visible){PaintHome();RefreshHostStatus();} }; timer.Start(); RefreshPad();
            try {
                if (initialization == null) initialization = Task.Run(() => chiaki_uwp_probe_init());
                int rc = await initialization;
                ready = rc == 0;
                coreStatus.Text = ready ? "Chiaki Core: INITIALIZED (0)" : "Chiaki Core: FAILED (" + rc + ")";
                if (ready) coreStatus.Foreground = new SolidColorBrush(Colors.LightGreen);
            } catch (Exception ex) { coreStatus.Text = "Native init: " + Error(ex); }
            await LoadSaved();
            UpdateButtons(); RestoreHomeFocus(consoleCard);RefreshHostStatus();
        }
        private void RefreshPad()
        {
            var pads = Gamepad.Gamepads;
            if (pads.Count == 0) { padStatus.Text = "Gamepad: not detected"; return; }
            var r = pads[0].GetCurrentReading();
            padStatus.Text = $"Gamepad: {pads.Count} | {r.Buttons} | L {r.LeftThumbstickX:F2}, {r.LeftThumbstickY:F2} | R {r.RightThumbstickX:F2}, {r.RightThumbstickY:F2} | LT {r.LeftTrigger:F2} RT {r.RightTrigger:F2}";
        }
        private static string Error(Exception ex) { return ex.GetType().Name + " (0x" + ex.HResult.ToString("X8") + ")"; }
        private static string CString(byte[] bytes, int offset, int length)
        {
            int count = 0; while (count < length && bytes[offset + count] != 0) count++;
            return Encoding.UTF8.GetString(bytes, offset, count);
        }
        private static string Nick(byte[] bytes) {
            string name = CString(bytes, 46, 32); return String.IsNullOrWhiteSpace(name) ? "PS5" : name;
        }
        private static byte[] ParseAccount(string input)
        {
            string value = input.Trim(); ulong number;
            if (UInt64.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out number)) {
                byte[] b = new byte[8]; for (int i = 0; i < 8; i++) b[i] = (byte)(number >> (8*i)); return b;
            }
            byte[] decoded = Convert.FromBase64String(value);
            if (decoded.Length != 8) throw new FormatException(); return decoded;
        }
        private static bool IPv4(string input, out string address)
        {
            address = null; IPAddress parsed;
            var parts = input.Split('.');
            if (parts.Length != 4) return false;
            foreach (string p in parts) {
                byte n; if (!Byte.TryParse(p, NumberStyles.None, CultureInfo.InvariantCulture, out n) || p != n.ToString(CultureInfo.InvariantCulture)) return false;
            }
            if (!IPAddress.TryParse(input, out parsed) || parsed.AddressFamily != AddressFamily.InterNetwork) return false;
            byte[] b = parsed.GetAddressBytes();
            if (b[0] == 0 || b[0] == 127 || b[0] >= 224) return false;
            address = parsed.ToString(); return true;
        }
        private void UpdateButtons() {
            pair.IsEnabled = ready && !busy && !active;
            UpdateHaControls();
            hapMode.IsEnabled=hapTestButton.IsEnabled=!busy&&!active;
            hapStrength.IsEnabled=!busy&&!active&&hapMode.SelectedIndex!=0;
            hapDetail.IsEnabled=hapTrigger.IsEnabled=!busy&&!active&&hapMode.SelectedIndex>=2;
            if(active&&!busy)hapStatus.Text=HapticDiagnostics();
            optChoice.IsEnabled=pipelineChoice.IsEnabled=probeButton.IsEnabled=benchButton.IsEnabled=bench12Button.IsEnabled=decodeButton.IsEnabled=hdrColorButton.IsEnabled=!busy && !active;
            benchText.Visibility=active?Visibility.Collapsed:Visibility.Visible;
            probeText.Visibility=active?Visibility.Collapsed:Visibility.Visible;
            // Never disable the menu controls: gray states are guarded in handlers.
            PaintHome();
            qpCapture.IsEnabled=!busy&&!active;
            hudStyle.IsEnabled=!busy&&!active; videoShow.IsEnabled=active && gpuActive && !busy;
            forget.IsEnabled = !busy && !active && ApplicationData.Current.LocalSettings.Values.ContainsKey(StoreKey);
            ip.IsEnabled = account.IsEnabled = pin.IsEnabled = !busy && !active;
            pairingPanel.Visibility=active?Visibility.Collapsed:Visibility.Visible;
            audioMode65.IsEnabled=!busy&&!active;
            fastInput.IsEnabled=!busy&&!active;fastHaptics.IsEnabled=!busy&&!active;
            if(!CanFastInput()){StopFastInput();inputLast=0;}
            videoWake.IsEnabled=!busy&&!active;
            labVideo77.IsEnabled=labNet77.IsEnabled=labBudget77.IsEnabled=!busy&&!active;
            reuseGpu.IsEnabled=!busy&&!active;
            presentationProbe.IsEnabled=!busy&&!active;
            bitrateMode.IsEnabled=renderChoice.IsEnabled=textureChoice.IsEnabled=codecChoice.IsEnabled=pacingChoice.IsEnabled=!busy && !active;UpdateAudioControls65();
            effectChoice.IsEnabled=!busy && !active;sharpChoice.IsEnabled=effectChoice.IsEnabled && effectChoice.SelectedIndex!=0;
            refreshVideo.IsEnabled=active && gpuActive && !busy; resetVideo.IsEnabled=active && !busy;
            bitrateChoice.IsEnabled=!busy && !active;
            experiment78.IsEnabled=bitrateChoice.IsEnabled;
        }
        private async Task LoadSaved()
        {
            var values = ApplicationData.Current.LocalSettings.Values;
            if (!values.ContainsKey(StoreKey)) { savedStatus.Text = "Saved console: none"; return; }
            byte[] record = null;
            try {
                string encrypted = (string)values[StoreKey];
                var plain = await new DataProtectionProvider().UnprotectAsync(CryptographicBuffer.DecodeFromBase64String(encrypted));
                var fields = CryptographicBuffer.ConvertBinaryToString(BinaryStringEncoding.Utf8, plain).Split('|');
                if (fields.Length != 4 || fields[0] != "1") throw new FormatException();
                string host; if (!IPv4(fields[1], out host)) throw new FormatException();
                record = Convert.FromBase64String(fields[3]);
                if (record.Length != PairBytes || ParseAccount(fields[2]).Length != 8 || BitConverter.ToUInt32(record, 0) != 1000100) throw new FormatException();
                ip.Text = host; account.Text = fields[2];
                savedStatus.Text = "Saved console: " + Nick(record) + " @ " + host + " (restored)"; hasSaved = true;savedHost=host;savedNick=Nick(record);powerState=0;probeEpoch++;
            } catch (Exception ex) { savedStatus.Text = "Saved console could not be read: " + Error(ex) + ". Forget or pair again."; }
            finally { if (record != null) Array.Clear(record, 0, record.Length); }
        }
        private async Task Save(string host, byte[] id, byte[] data)
        {
            string record = "1|" + host + "|" + Convert.ToBase64String(id) + "|" + Convert.ToBase64String(data);
            var encrypted = await new DataProtectionProvider("LOCAL=user").ProtectAsync(
                CryptographicBuffer.ConvertStringToBinary(record, BinaryStringEncoding.Utf8));
            ApplicationData.Current.LocalSettings.Values[StoreKey] = CryptographicBuffer.EncodeToBase64String(encrypted);
        }
        private void ForgetClicked(object sender, RoutedEventArgs e) {
            ApplicationData.Current.LocalSettings.Values.Remove(StoreKey); hasSaved = false;savedHost="";savedNick="";powerState=0;probeEpoch++;
            savedStatus.Text = "Saved console: none"; result.Text = "Local pairing record removed."; UpdateButtons();RestoreHomeFocus(pair);
        }
        private async void PairClicked(object sender, RoutedEventArgs e)
        {
            if (!ready || busy || active) return;
            string host; uint code;
            if (!IPv4(ip.Text.Trim(), out host)) { result.Text = "Enter a valid PS5 IPv4 address."; return; }
            if (pin.Text.Length != 8 || !UInt32.TryParse(pin.Text, NumberStyles.None, CultureInfo.InvariantCulture, out code)) {
                result.Text = "Enter the eight-digit Remote Play PIN."; return;
            }
            byte[] id;
            try { id = ParseAccount(account.Text); } catch (FormatException) { result.Text = "Account ID must be Base64 (8 bytes) or unsigned decimal."; return; }
            byte[] data = new byte[PairBytes]; byte[] logs = new byte[8192];
            busy = true; pin.Text = ""; UpdateButtons(); result.Text = "Pairing with " + host + " ...";
            try {
                byte[] hostBytes = Encoding.ASCII.GetBytes(host + "\0");
                int rc = await Task.Run(() => chiaki_uwp_pair(hostBytes, id, id.Length, code, data, data.Length, logs, logs.Length));
                string diagnostic = CString(logs, 0, logs.Length);
                if (rc != 0) { result.Text = "PAIRING FAILED (" + rc + ")\n" + diagnostic; return; }
                result.Text = "PAIRING SUCCESS: " + Nick(data) + "\nSaving encrypted record...";
                try {
                    await Save(host, id, data); hasSaved = true;savedHost=host;savedNick=Nick(data);powerState=0;probeEpoch++;
                    savedStatus.Text = "Saved console: " + Nick(data) + " @ " + host;
                    result.Text = "PAIRING SUCCESS / SAVED\nRestart the app to verify the saved console.\n" + diagnostic;
                } catch (Exception ex) {
                    result.Text = "PAIRING SUCCESS, NOT SAVED: " + Error(ex) + "\nNo plaintext fallback. Pair again after restart if necessary.";
                }
            } catch (Exception ex) { result.Text = "Native pairing error: " + Error(ex); }
            finally { Array.Clear(data, 0, data.Length); Array.Clear(id, 0, id.Length); busy = false; UpdateButtons();RestoreHomeFocus(pair); }
        }
    }
}
'''

from pathlib import Path
import xml.etree.ElementTree as ET
p=Path('smoke/App.cs')
assert 'chiaki_uwp_pair' in p.read_text(encoding='utf-8')
p.write_text(app,encoding='utf-8')
p=Path('smoke/Package.appxmanifest')
s=p.read_text(encoding='utf-8')
assert s.count('Version="0.0.3.0"')==1
s=s.replace('Version="0.0.3.0"','Version="1.0.0.1"',1)
s=s.replace('IgnorableNamespaces="uap mp"','xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities" IgnorableNamespaces="uap mp rescap"')
assert 'xmlns:rescap=' in s and s.count('</Capabilities>')==1
s=s.replace('</Capabilities>','<rescap:Capability Name="hevcPlayback"/></Capabilities>')
assert s.count('Name="ChiakiXbox.Smoke"')==1
s=s.replace('Name="ChiakiXbox.Smoke"','Name="ChiakiXbox.PaceAB1"',1)
assert s.count('Chiaki Xbox Native')==2
s=s.replace('Chiaki Xbox Native','Chiaki Pace')
assert s.count('14fdf50b-263a-4b4b-92bf-2396f31cfe68')==1
s=s.replace('14fdf50b-263a-4b4b-92bf-2396f31cfe68','6e05f762-51c7-41e4-a0b8-7ae66a02c9a9',1)
s=s.replace('Description="Native core integration test"','Description="Chiaki Pace"')
s=s.replace('BackgroundColor="#161616"','BackgroundColor="#04317E"')
s=s.replace('<uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png"/>','<uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png" Square71x71Logo="Assets\\Square71x71Logo.png" Square310x310Logo="Assets\\Square310x310Logo.png"/>')
s=s.replace('<uap:SplashScreen Image="Assets\\SplashScreen.png"/>','<uap:SplashScreen Image="Assets\\SplashScreen.png" BackgroundColor="#04317E"/>')
assert 'Square71x71Logo=' in s and 'Square310x310Logo=' in s
ET.fromstring(s)
p.write_text(s,encoding='utf-8')
# Include the full upstream copyright and permission notices in the application.
from shutil import copy2
copy2('logs/fidelityfx-notices.txt','smoke/fidelityfx-notices.txt')
p=Path('smoke/Smoke.csproj');s=p.read_text(encoding='utf-8');assert s.count('<Compile Include="App.cs" />')==1
s=s.replace('<Compile Include="App.cs" />','<Compile Include="App.cs" /><Content Include="fidelityfx-notices.txt" />')
p.write_text(s,encoding='utf-8')
print('Chiaki Pace 1.0 interface prepared with separate package identity.')

# Frozen KHRASTAL EDITION brand resources.
BRAND_ASSETS = {'personal-scene.png': ('branding/personal-scene.png', '9592d2a45ab7d4a4f2a7f0867df2b172d1d2203658b1bcf5457466b68fac5648'), 'chiaki-wordmark.png': ('branding/chiaki-wordmark-87a63b0c401aafab.png', '87a63b0c401aafab9891227f1d9f08a638f98fdf714f6fb7e601ae1167873fb4')}
import hashlib
from pathlib import Path
from shutil import copy2
p=Path('smoke/Smoke.csproj');s=p.read_text(encoding='utf-8')
anchor='<Compile Include="App.cs" />'
assert s.count(anchor)==1
for name,(source,sha) in BRAND_ASSETS.items():
    data=Path(source).read_bytes()
    assert hashlib.sha256(data).hexdigest()==sha, 'Brand asset checksum mismatch: '+source
    Path('smoke',name).write_bytes(data)
    assert '<Content Include="'+name+'" />' not in s
    s=s.replace(anchor,anchor+'<Content Include="'+name+'" />',1)
p.write_text(s,encoding='utf-8')
print('SUCCESS: Frozen branding verified and staged.')

# Verified resources from the exact workflow-dispatch commit (not the frozen baseline).
import zipfile, struct
archive=Path('personal69-resources/branding/personal-0071/assets.zip')
assert hashlib.sha256(archive.read_bytes()).hexdigest()=='97073261b992e22780e14dba0a2176a0231832543d5759638c6799353c86ffda'
spec={'SplashScreen.png': {'sha256': '7dd016a8e9481ee556eaa4f3adccbd2dc10886484505f4990a35567c8626f6f2', 'size': [620, 300]}, 'SplashScreen.scale-125.png': {'sha256': '7bf774c86b1d58b7b3aebe66a50c57fc386e9c508509159f117936d837a12fa1', 'size': [775, 375]}, 'SplashScreen.scale-150.png': {'sha256': '44d2012efb119c26aa2d173dc5fa19c7630508208386ea8110686f878ab402aa', 'size': [930, 450]}, 'SplashScreen.scale-200.png': {'sha256': 'd8ef8bb88a340f6b6c6c6f293037691f942510289f6cca3e46465da07899b0a3', 'size': [1240, 600]}, 'SplashScreen.scale-250.png': {'sha256': '5818e6f95bd0309e889db1034d07b10ae2aa632e8b8d1df71538addd5f606989', 'size': [1550, 750]}, 'SplashScreen.scale-300.png': {'sha256': 'de8b48b2121a71a2f67a9d62a4d46098192a05abcea937465a1ee0544b448919', 'size': [1860, 900]}, 'SplashScreen.scale-400.png': {'sha256': '679270ea8ddc061ecae3d8fc6f1742ed846a1c6399859dcd06dab1b000bd8a6d', 'size': [2480, 1200]}, 'Square150x150Logo.png': {'sha256': 'eef8e90fb4f93e707af7d0065ce2d43095dfe13a87d266934a260b9095f41593', 'size': [150, 150]}, 'Square150x150Logo.scale-125.png': {'sha256': '4c4b4fe87c6241b6c9e7af03ff94c6b131c577c6a649af8e0086af796baa871e', 'size': [188, 188]}, 'Square150x150Logo.scale-150.png': {'sha256': '65359a7de73a51f597bc8fd7d7ec6472e9c9829739df0230659aede955258584', 'size': [225, 225]}, 'Square150x150Logo.scale-200.png': {'sha256': '77f7e33d75bc6d74adbb861c90f256c3ecd0af17f1836e167a3fc942de09832a', 'size': [300, 300]}, 'Square150x150Logo.scale-250.png': {'sha256': '0c711b7f309d778f9e6385fba745a51170382150f096c4e4d2037cf8a31f3405', 'size': [375, 375]}, 'Square150x150Logo.scale-300.png': {'sha256': 'addba71b0c2de0b9f7763182f2f7b6d1ce3b15c6e5a83cc148a4264a0528c225', 'size': [450, 450]}, 'Square150x150Logo.scale-400.png': {'sha256': 'f7b8b8bf561adc122a4d0d1a588ce2f9ff08ac380fc3528f92a4cc6a4434f4ae', 'size': [600, 600]}, 'Square310x310Logo.png': {'sha256': '76bdce88e53c63b1617a1118b1bec22b9804e9584fe9d4166bf41c147e337131', 'size': [310, 310]}, 'Square310x310Logo.scale-125.png': {'sha256': '835c5efc63010f8740220e709530d36c1e88406c702b04fade33363df3710c29', 'size': [388, 388]}, 'Square310x310Logo.scale-150.png': {'sha256': 'dbdc855b53fc306a5bab29d93b358c648044183541db0e80f7d84c6501d27c1b', 'size': [465, 465]}, 'Square310x310Logo.scale-200.png': {'sha256': '40c0c3dc513074a21d49fa854c39b8a4b916dcf00e0d0e40378fc37ef614d2e7', 'size': [620, 620]}, 'Square310x310Logo.scale-250.png': {'sha256': '8cf0e24d2606dc6f4ea2c32b65cb3ed4555bf99412ff1380713bae855bcc3345', 'size': [775, 775]}, 'Square310x310Logo.scale-300.png': {'sha256': 'c00c960effcc8666df0cda9aef71d7902cce880cc7d19e10c507902eaf1a5bcf', 'size': [930, 930]}, 'Square310x310Logo.scale-400.png': {'sha256': '6be9e9fdb4210271b7fad4e8eb0b6213c1485eba42c4222315b2c8d680cc6cce', 'size': [1240, 1240]}, 'Square44x44Logo.png': {'sha256': '3affb53aa3e9c3296e715390bf9cc0cbfb1f10ff24de55cbc2b4b32c65df5f7d', 'size': [44, 44]}, 'Square44x44Logo.scale-125.png': {'sha256': '9d8ff506f8d046d81a11d85b6148f19354e8e43aa710370bc16a1e3d261e52d4', 'size': [55, 55]}, 'Square44x44Logo.scale-150.png': {'sha256': '4739d9647a08b1a89b9a0ce6238259f8612baab05c7335e402bef8398ce3641e', 'size': [66, 66]}, 'Square44x44Logo.scale-200.png': {'sha256': 'e1db529a91593bb8e5c23a9907aa9218fd617dc5035492b3670a190a8febae9a', 'size': [88, 88]}, 'Square44x44Logo.scale-250.png': {'sha256': '250a34322b2ac01612afcc4673cb5598914d5ee3fd7c1bf5c9e7d32d8e61f883', 'size': [110, 110]}, 'Square44x44Logo.scale-300.png': {'sha256': 'd5f9e8ac3a57cd1ca4a04340c833b352f690e5e1de050f253f741e9a931bf4a5', 'size': [132, 132]}, 'Square44x44Logo.scale-400.png': {'sha256': 'b7beaf7b20196aadad7538a7c92c6fffa907d3ccf62240edb07afe539ef19fde', 'size': [176, 176]}, 'Square44x44Logo.targetsize-16.png': {'sha256': '38b65bb517e984251a7fc0f1df724f50e97f4e548748c07b36b542a151ee0f21', 'size': [16, 16]}, 'Square44x44Logo.targetsize-16_altform-lightunplated.png': {'sha256': '38b65bb517e984251a7fc0f1df724f50e97f4e548748c07b36b542a151ee0f21', 'size': [16, 16]}, 'Square44x44Logo.targetsize-16_altform-unplated.png': {'sha256': '38b65bb517e984251a7fc0f1df724f50e97f4e548748c07b36b542a151ee0f21', 'size': [16, 16]}, 'Square44x44Logo.targetsize-20.png': {'sha256': 'a7c57c8acdc8e551d04f4af0640dc0c6e33ac29a84d0ed21d47c4eb1483ef839', 'size': [20, 20]}, 'Square44x44Logo.targetsize-20_altform-lightunplated.png': {'sha256': 'a7c57c8acdc8e551d04f4af0640dc0c6e33ac29a84d0ed21d47c4eb1483ef839', 'size': [20, 20]}, 'Square44x44Logo.targetsize-20_altform-unplated.png': {'sha256': 'a7c57c8acdc8e551d04f4af0640dc0c6e33ac29a84d0ed21d47c4eb1483ef839', 'size': [20, 20]}, 'Square44x44Logo.targetsize-24.png': {'sha256': 'b7aa76af007ff9a29bf52ced6b70563c04320270b5f4716760a9a8e90ace2af8', 'size': [24, 24]}, 'Square44x44Logo.targetsize-24_altform-lightunplated.png': {'sha256': 'b7aa76af007ff9a29bf52ced6b70563c04320270b5f4716760a9a8e90ace2af8', 'size': [24, 24]}, 'Square44x44Logo.targetsize-24_altform-unplated.png': {'sha256': 'b7aa76af007ff9a29bf52ced6b70563c04320270b5f4716760a9a8e90ace2af8', 'size': [24, 24]}, 'Square44x44Logo.targetsize-256.png': {'sha256': 'bec05a2374da2fdf233ea6f7c31b4264bd586e8d85ef17646248de96ecab9020', 'size': [256, 256]}, 'Square44x44Logo.targetsize-256_altform-lightunplated.png': {'sha256': 'bec05a2374da2fdf233ea6f7c31b4264bd586e8d85ef17646248de96ecab9020', 'size': [256, 256]}, 'Square44x44Logo.targetsize-256_altform-unplated.png': {'sha256': 'bec05a2374da2fdf233ea6f7c31b4264bd586e8d85ef17646248de96ecab9020', 'size': [256, 256]}, 'Square44x44Logo.targetsize-30.png': {'sha256': '4886610617bb0c0a4c262af15cbb1b51e368262354587c31743ec13f29ed64f0', 'size': [30, 30]}, 'Square44x44Logo.targetsize-30_altform-lightunplated.png': {'sha256': '4886610617bb0c0a4c262af15cbb1b51e368262354587c31743ec13f29ed64f0', 'size': [30, 30]}, 'Square44x44Logo.targetsize-30_altform-unplated.png': {'sha256': '4886610617bb0c0a4c262af15cbb1b51e368262354587c31743ec13f29ed64f0', 'size': [30, 30]}, 'Square44x44Logo.targetsize-32.png': {'sha256': 'fe8dcb0ee971d408ac6c659b69f6666d06fccbb54b632e6617cb5443eaacae23', 'size': [32, 32]}, 'Square44x44Logo.targetsize-32_altform-lightunplated.png': {'sha256': 'fe8dcb0ee971d408ac6c659b69f6666d06fccbb54b632e6617cb5443eaacae23', 'size': [32, 32]}, 'Square44x44Logo.targetsize-32_altform-unplated.png': {'sha256': 'fe8dcb0ee971d408ac6c659b69f6666d06fccbb54b632e6617cb5443eaacae23', 'size': [32, 32]}, 'Square44x44Logo.targetsize-36.png': {'sha256': '7dc862a2c57cd63777037fe7960e5d6be30a99b7b59046aaa52d52410ccbf5e0', 'size': [36, 36]}, 'Square44x44Logo.targetsize-36_altform-lightunplated.png': {'sha256': '7dc862a2c57cd63777037fe7960e5d6be30a99b7b59046aaa52d52410ccbf5e0', 'size': [36, 36]}, 'Square44x44Logo.targetsize-36_altform-unplated.png': {'sha256': '7dc862a2c57cd63777037fe7960e5d6be30a99b7b59046aaa52d52410ccbf5e0', 'size': [36, 36]}, 'Square44x44Logo.targetsize-40.png': {'sha256': '98ace9f334a14d03e5e6c7c14c813790e08c6df5273eccd202fbf26ae6502745', 'size': [40, 40]}, 'Square44x44Logo.targetsize-40_altform-lightunplated.png': {'sha256': '98ace9f334a14d03e5e6c7c14c813790e08c6df5273eccd202fbf26ae6502745', 'size': [40, 40]}, 'Square44x44Logo.targetsize-40_altform-unplated.png': {'sha256': '98ace9f334a14d03e5e6c7c14c813790e08c6df5273eccd202fbf26ae6502745', 'size': [40, 40]}, 'Square44x44Logo.targetsize-48.png': {'sha256': 'fd3e00a8e9a032c9471a468327746a62e03cbc58805e7e3a74d4f8db46c43d6b', 'size': [48, 48]}, 'Square44x44Logo.targetsize-48_altform-lightunplated.png': {'sha256': 'fd3e00a8e9a032c9471a468327746a62e03cbc58805e7e3a74d4f8db46c43d6b', 'size': [48, 48]}, 'Square44x44Logo.targetsize-48_altform-unplated.png': {'sha256': 'fd3e00a8e9a032c9471a468327746a62e03cbc58805e7e3a74d4f8db46c43d6b', 'size': [48, 48]}, 'Square44x44Logo.targetsize-60.png': {'sha256': 'dfb4cffaef0c3683e62cc4f67aa5b2dab5d0823f8aa257672beb09dab9845fb0', 'size': [60, 60]}, 'Square44x44Logo.targetsize-60_altform-lightunplated.png': {'sha256': 'dfb4cffaef0c3683e62cc4f67aa5b2dab5d0823f8aa257672beb09dab9845fb0', 'size': [60, 60]}, 'Square44x44Logo.targetsize-60_altform-unplated.png': {'sha256': 'dfb4cffaef0c3683e62cc4f67aa5b2dab5d0823f8aa257672beb09dab9845fb0', 'size': [60, 60]}, 'Square44x44Logo.targetsize-64.png': {'sha256': 'acaeb1873f49a1732e63e383209a3f1c3505b906441718bb0a3a701baef91a1f', 'size': [64, 64]}, 'Square44x44Logo.targetsize-64_altform-lightunplated.png': {'sha256': 'acaeb1873f49a1732e63e383209a3f1c3505b906441718bb0a3a701baef91a1f', 'size': [64, 64]}, 'Square44x44Logo.targetsize-64_altform-unplated.png': {'sha256': 'acaeb1873f49a1732e63e383209a3f1c3505b906441718bb0a3a701baef91a1f', 'size': [64, 64]}, 'Square44x44Logo.targetsize-72.png': {'sha256': 'ed144e65b8c4cfcc77f10db729c4f576de74328749320a0e609ab5c4c9a51f2a', 'size': [72, 72]}, 'Square44x44Logo.targetsize-72_altform-lightunplated.png': {'sha256': 'ed144e65b8c4cfcc77f10db729c4f576de74328749320a0e609ab5c4c9a51f2a', 'size': [72, 72]}, 'Square44x44Logo.targetsize-72_altform-unplated.png': {'sha256': 'ed144e65b8c4cfcc77f10db729c4f576de74328749320a0e609ab5c4c9a51f2a', 'size': [72, 72]}, 'Square44x44Logo.targetsize-80.png': {'sha256': 'fc3da22e7a47b37920d5699f5d88892a23ba39edfe5f8862a0a5606208e883fa', 'size': [80, 80]}, 'Square44x44Logo.targetsize-80_altform-lightunplated.png': {'sha256': 'fc3da22e7a47b37920d5699f5d88892a23ba39edfe5f8862a0a5606208e883fa', 'size': [80, 80]}, 'Square44x44Logo.targetsize-80_altform-unplated.png': {'sha256': 'fc3da22e7a47b37920d5699f5d88892a23ba39edfe5f8862a0a5606208e883fa', 'size': [80, 80]}, 'Square44x44Logo.targetsize-96.png': {'sha256': '5c58c7ddf9da73d427ab2610f91fdd0fd9f05c6d3a756419f52234dec372665f', 'size': [96, 96]}, 'Square44x44Logo.targetsize-96_altform-lightunplated.png': {'sha256': '5c58c7ddf9da73d427ab2610f91fdd0fd9f05c6d3a756419f52234dec372665f', 'size': [96, 96]}, 'Square44x44Logo.targetsize-96_altform-unplated.png': {'sha256': '5c58c7ddf9da73d427ab2610f91fdd0fd9f05c6d3a756419f52234dec372665f', 'size': [96, 96]}, 'Square71x71Logo.png': {'sha256': 'd10983f9c80fc7ccffae98ec7c34ebdcfe3dbc6dc46c04216c10c501bdfcb01a', 'size': [71, 71]}, 'Square71x71Logo.scale-125.png': {'sha256': '29ade8105eac8929639801ea98b2db8d493de388079f131a797ce8c049228397', 'size': [89, 89]}, 'Square71x71Logo.scale-150.png': {'sha256': '46404a02e5f26cb7e77f083ea930bc7d53c257172d7cd2f9d4735d710728104d', 'size': [107, 107]}, 'Square71x71Logo.scale-200.png': {'sha256': '7886c98f73433fdeb74ee71fe178a40e4a4842a08490dbee6da0cfff4de64063', 'size': [142, 142]}, 'Square71x71Logo.scale-250.png': {'sha256': 'f8d98bc8efd16d1d106d07f9873bb14933da362fac7b1c23511780d213d456f4', 'size': [178, 178]}, 'Square71x71Logo.scale-300.png': {'sha256': 'feec65cc99eadace52e149c1bd2a0f71c2224eca30107f4ce4135df0d9723a1f', 'size': [213, 213]}, 'Square71x71Logo.scale-400.png': {'sha256': '6114c30b01fbb602379971cb05eecbff02304dd1f18bf3af1be61546fb6406df', 'size': [284, 284]}, 'StoreLogo.png': {'sha256': 'db942f55d62eeac97d90e63f35d4bfd923cb3ef714f77d8373657e54b4fedc66', 'size': [50, 50]}, 'StoreLogo.scale-125.png': {'sha256': 'af7027a71e958e60413827ee5c68ff21310a1b96789e6ccb11b52e4a84bc3e23', 'size': [63, 63]}, 'StoreLogo.scale-150.png': {'sha256': '430899a9338ef9746e1120e86fabc959067d4a0263185df52b8a627f031f0b26', 'size': [75, 75]}, 'StoreLogo.scale-200.png': {'sha256': 'a0fdd025349678db9cd269680006227c2f00acb8abfe1d28075eb75bbb60646b', 'size': [100, 100]}, 'StoreLogo.scale-250.png': {'sha256': 'fb0496210400048a807208f666034b9e037a4b54a53f76824b378a138a32c489', 'size': [125, 125]}, 'StoreLogo.scale-300.png': {'sha256': 'eef8e90fb4f93e707af7d0065ce2d43095dfe13a87d266934a260b9095f41593', 'size': [150, 150]}, 'StoreLogo.scale-400.png': {'sha256': '962b97d2eb0c89d4d0c041d8bf8ac900c0f6a6378f8154b558df3794dc3fa9e8', 'size': [200, 200]}, 'Wide310x150Logo.png': {'sha256': 'b9f77ceef1546846a2726818d975b077aac2362f3bcd3896b054a7e9f54f0adb', 'size': [310, 150]}, 'Wide310x150Logo.scale-125.png': {'sha256': 'a5ec15af97abbba211f731cdc5fdb2bac2621f50328cf944b75ccb2419a9cb0b', 'size': [388, 188]}, 'Wide310x150Logo.scale-150.png': {'sha256': '65719b892dd7688974232c0530dbb89d406ad6225df182f8814cc44e829297e0', 'size': [465, 225]}, 'Wide310x150Logo.scale-200.png': {'sha256': '7dd016a8e9481ee556eaa4f3adccbd2dc10886484505f4990a35567c8626f6f2', 'size': [620, 300]}, 'Wide310x150Logo.scale-250.png': {'sha256': '7bf774c86b1d58b7b3aebe66a50c57fc386e9c508509159f117936d837a12fa1', 'size': [775, 375]}, 'Wide310x150Logo.scale-300.png': {'sha256': '44d2012efb119c26aa2d173dc5fa19c7630508208386ea8110686f878ab402aa', 'size': [930, 450]}, 'Wide310x150Logo.scale-400.png': {'sha256': 'd8ef8bb88a340f6b6c6c6f293037691f942510289f6cca3e46465da07899b0a3', 'size': [1240, 600]}}
folder=Path('smoke/Assets')
folder.mkdir(exist_ok=True)
stems={name.split('.')[0] for name in spec}
for path in folder.glob('*.png'):
    if path.name.split('.')[0] in stems:
        path.unlink()
with zipfile.ZipFile(archive) as z:
    assert set(z.namelist())==set(spec) and len(z.namelist())==len(spec)
    for name,info in spec.items():
        data=z.read(name)
        assert len(data)<=190000, "APPX3207 logo size: "+name
        assert data[:8]==b'\x89PNG\r\n\x1a\n' and list(struct.unpack('>II',data[16:24]))==info['size'], name
        assert hashlib.sha256(data).hexdigest()==info['sha256'], name
        (folder/name).write_bytes(data)
print('SUCCESS: Verified and staged',len(spec),'Personal icon resources.')
