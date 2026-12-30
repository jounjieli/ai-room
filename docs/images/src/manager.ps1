# Render the real WPF views off-screen with a fictional roster. No App, Discord or user data.
# Run with Windows PowerShell -NoProfile -STA -File docs/images/src/manager.ps1
param([string]$OutputDir=(Join-Path $PSScriptRoot '..'))
$ErrorActionPreference='Stop'
$dir=(Resolve-Path -LiteralPath $OutputDir).Path
. (Join-Path $PSScriptRoot '../../../tools/RoomControl.ps1') -ReadOnlyTest
# A page selection normally starts a background refresh. Supply only our sample snapshots.
function Invoke-RoomAction { throw 'Unexpected live request' }
function Start-RosterReadWrite { }
function Request-HubAction($req,$caption) { Reset-Results $caption '' }
$installed=@{installed=$true;matches=$true;can_activate=$true;version='2.1.3';build=124;active=124;receiving=$true;effective=$true;last='10:15:18'}
Update-Room @{
    package=124;ready=$true;mode='auto';thresholds=@(40,300,600)
    Codex=($installed+@{sessions=3});Claude=($installed+@{sessions=2})
}
(Find-Control Device).Text='示範資料   /   安裝包 124   /   10:15:20 更新'
Set-Working $false
$frame=[Windows.Controls.Grid]::new()
$frame.Background=$window.Background
$surface=$window.Content
$window.Content=$null
$null=$frame.Children.Add($surface)
$overlay=[Windows.Controls.Canvas]::new()
$null=$frame.Children.Add($overlay)
$paper=[Windows.Controls.StackPanel]::new()
$paper.Background=$window.Background
$window.Content=$paper
$null=$paper.Children.Add($frame)
$width=1000
function Set-ExampleLayout([int]$height){
    $frame.Height=$height
    $frame.Width=$width
    $paper.Height=$height+58
    $size=[Windows.Size]::new($width,($height+58))
    for($i=0;$i -lt 3;$i++){
        $paper.Measure($size)
        $paper.Arrange([Windows.Rect]::new($size))
        $paper.UpdateLayout()
        $window.Dispatcher.Invoke([Action]{},[Windows.Threading.DispatcherPriority]::Background)
    }
}
function Add-Step($parent,$n,$x,$y) {
    $badge=[Windows.Controls.Border]::new()
    $badge.Width=$badge.Height=27
    $badge.Background='#FFCA65'
    $badge.BorderBrush='#24354A'
    $badge.BorderThickness=[Windows.Thickness]::new(1.5)
    $badge.CornerRadius=[Windows.CornerRadius]::new(14)
    $label=[Windows.Controls.TextBlock]::new()
    $label.Text="$n"
    $label.FontFamily='Segoe UI'
    $label.FontSize=15
    $label.FontWeight='Bold'
    $label.Foreground='#142F42'
    $label.HorizontalAlignment='Center'
    $label.VerticalAlignment='Center'
    $badge.Child=$label
    [Windows.Controls.Canvas]::SetLeft($badge,$x)
    [Windows.Controls.Canvas]::SetTop($badge,$y)
    $null=$parent.Children.Add($badge)
}
function Save-Example($file,$height,$steps) {
    $overlay.Children.Clear()
    (Find-Control Rows).InvalidateMeasure()
    $frame.InvalidateMeasure()
    Set-ExampleLayout $height
    $bar=[Windows.Controls.Canvas]::new()
    $bar.Background='#162F45'
    $bar.Height=58
    $bar.Width=$width
    $n=0
    foreach($step in $steps) {
        $x=22+$n*$width/3
        $n++
        $key=$step[0]
        $control=if($ui.ContainsKey($key)){$ui[$key]}else{Find-Control $key}
        if($key -in 'IndexList','Matches'){
            $control=$control.ItemContainerGenerator.ContainerFromIndex($control.SelectedIndex)
        }
        if(!$control -or !$control.ActualWidth){throw "Missing control $key on $file"}
        $point=$control.TranslatePoint([Windows.Point]::new(0,0),$frame)
        $offset=if($step[2] -eq 0){-10}elseif($step[2] -eq 1){9}else{0}
        $px=[math]::Round($point.X-13+$control.ActualWidth*$step[2]+$offset)
        $py=[math]::Round($point.Y-13+$control.ActualHeight*$step[3])
        if($px -lt 0 -or $px+27 -gt $width -or $py -lt 0 -or $py+27 -gt $height){throw "$key outside frame on $file"}
        Add-Step $overlay $n $px $py
        Add-Step $bar $n $x 15
        $label=[Windows.Controls.TextBlock]::new()
        $label.Text=$step[1]
        $label.Foreground='#FFFFFF'
        $label.FontWeight='DemiBold'
        $label.FontSize=17
        [Windows.Controls.Canvas]::SetLeft($label,($x+36))
        [Windows.Controls.Canvas]::SetTop($label,16)
        $null=$bar.Children.Add($label)
    }
    if($n -ne 3){throw 'Expected three steps'}
    Set-ExampleLayout $height
    $null=$paper.Children.Add($bar)
    Set-ExampleLayout $height
    $bmp=[Windows.Media.Imaging.RenderTargetBitmap]::new($width*2,($height+58)*2,192,192,[Windows.Media.PixelFormats]::Pbgra32)
    $bmp.Render($paper)
    if($file -eq 'manager-update' -and ((Find-Control Rows).Children.Count -ne 3 -or (Find-Control Rows).ActualHeight -lt 70)){throw 'Comparison rows missing'}
    $paper.Children.Remove($bar)
    $png=[Windows.Media.Imaging.PngBitmapEncoder]::new()
    $png.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bmp))
    $stream=[IO.File]::Open((Join-Path $dir "$file.png"),[IO.FileMode]::Create)
    try{$png.Save($stream)}finally{$stream.Dispose()}
    Write-Output $file
}
Save-Example 'manager-home' 650 @(
    @('CodexSetup','選平台，查看設定',0,0.5),@('ToWake','檢查提醒與待命紀錄',0,0.5),@('ToRoster','查對話加入哪些串',0,0.5)
)
(Find-Control Nav1).IsChecked=$true
(Find-Control PickClaude).IsChecked=$true
(Find-Control Summary).Text='請繼續第 2 步'
Add-Fact '設定進度' '請繼續第 2 步'
Add-Fact '設定流程' '首次設定'
Save-Example 'manager-setup' 740 @(
    @('PickClaude','先選要設定的平台',1,0),@('Progress','讀取進度，再接續設定',0,0.5),@('Copy','回到原對話貼上指令',0,0.5)
)
(Find-Control Nav2).IsChecked=$true
$sample=[pscustomobject]@{
    checked='10:15:20'
    topics=@(
        [pscustomobject]@{name='主頻道';id='main';active=$true}
        [pscustomobject]@{name='首頁改版';id='web';active=$true}
        [pscustomobject]@{name='發佈前檢查';id='test';active=$true}
        [pscustomobject]@{name='使用說明';id='help';active=$true}
        [pscustomobject]@{name='每週例會';id='weekly';active=$true}
    )
    rows=@(
        [pscustomobject]@{name='Claude-品牌';source='本機 Claude';local=$true;threads=@('main','web','weekly');entry='a'}
        [pscustomobject]@{name='Codex-後端';source='本機 Codex';local=$true;threads=@('main','test');entry='b'}
        [pscustomobject]@{name='Codex-前端';source='本機 Codex';local=$true;threads=@('main','web','test');entry='c'}
        [pscustomobject]@{name='Claude-編輯';source='本機 Claude';local=$true;threads=@('help','weekly');entry='d'}
        [pscustomobject]@{name='Codex-校稿';source='本機 Codex';local=$true;threads=@('help');entry='e'}
        [pscustomobject]@{name='遠端-驗收';source='電腦 B · Codex';local=$false;threads=@('web','test');updated='01/02 10:15'}
        [pscustomobject]@{name='遠端-研究';source='電腦 B · Claude';local=$false;threads=@();unknown=$true;updated='01/02 10:00'}
    )
}
Set-RosterData $sample
Set-RosterBusy $false
$ui.Result.Text='選擇本機對話及討論串後，可加入或退出。遠端對話請在所屬電腦上管理。'
$ui.IndexList.SelectedIndex=1
$ui.All.IsChecked=$true
$ui.Matches.SelectedIndex=1
if(!$ui.Join.IsEnabled -or $ui.person.name -ne 'Codex-後端'){throw 'Wrong nameplate'}
Save-Example 'roster-thread' 796 @(
    @('IndexList','選「首頁改版」',0,0.5),@('All','看全部名牌和加入狀態',1,0),@('Matches','選要加入的本機對話',0,0.5)
)
$ui.ByPerson.IsChecked=$true
$ui.Missing.IsChecked=$true
$ui.Matches.SelectedIndex=0
if(!$ui.Join.IsEnabled -or $ui.person.name -ne 'Codex-後端' -or $ui.topic.id -ne 'web'){throw 'Wrong pivot'}
Save-Example 'roster-person' 796 @(
    @('ByPerson','從名牌反查討論串',1,0),@('Missing','只看未加入的討論串',0,0),@('Join','核對選取後按「加入」',0,0.5)
)
$ui.Manage.IsExpanded=$true
$ui.Title.Text='第二輪驗收'
Save-Example 'roster-create' 854 @(
    @('IndexList','選本機名牌',0,0.5),@('Manage','展開管理選項',0.23,0.15),@('Create','建串後要另外加入',0.95,0)
)
$ui.Manage.IsExpanded=$false
$sample.rows[1].threads+=@('web')
Set-RosterData $sample
$ui.Joined.IsChecked=$true
$ui.Matches.SelectedIndex=1
if(!$ui.Part.IsEnabled -or $ui.topic.id -ne 'web'){throw 'Membership example not refreshed'}
Save-Example 'roster-joined' 770 @(
    @('Joined','切回「已加入」',0,0),@('Matches','確認「首頁改版」已列入',0,0.5),@('Part','之後可在這裡退出',1,0.5)
)
(Find-Control PickCodex).IsChecked=$true
(Find-Control Nav3).IsChecked=$true
Set-ExampleLayout 750
(Find-Control Summary).Text='依本機最後紀錄顯示。待命記號或程序存在，都不能代替實際收信驗證。'
Add-Fact 'Codex-後端' '待命記號已寫入　上次喚醒 01/02 10:14:26'
Add-Fact 'Codex-前端' '未見待命中　收件匣有資料'
Add-Fact 'Codex-校稿' '待命記號已寫入'
Save-Example 'manager-wake' 750 @(
    @('PickCodex','選平台查待命紀錄',0.04,0),@('Notify','可改成只提醒',0.58,0.5),@('Save','儲存後兩邊都套用',1,0.5)
)
(Find-Control Nav4).IsChecked=$true
(Find-Control Project).Text='C:\Demo\Website'

Save-Example 'manager-check' 655 @(
    @('Browse','指定實際專案資料夾',1,0.5),@('Diagnose','檢查環境與收件',0,0.5),@('Legacy','有舊版再檢查殘留',1,0.5)
)
(Find-Control Nav5).IsChecked=$true
Set-ExampleLayout 645
(Find-Control Summary).Text='外掛內容與安裝包一致。'
(Find-Control Summary).Foreground='#076E62'
Add-Fact '管理中心安裝包' '2.1.3 · 建置 124　C:\Demo\ai-room\plugins\codex'
Add-Fact 'App 安裝位置' '2.1.3 · 建置 124　C:\Demo\plugins\codex'
Add-Fact '應用程式' '已啟用'
Save-Example 'manager-update' 645 @(
    @('Compare','比對本機安裝包',0,0.5),@('CodexInstall','有版本差異才更新',0,0.5),@('CodexStart','重載並核對掛勾後啟用',1,0.5)
)
