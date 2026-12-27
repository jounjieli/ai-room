param([string]$RenderTo, [switch]$Exercise, [string]$RenderRosterTo)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase
[xml]$markup=Get-Content (Join-Path $PSScriptRoot 'RoomControl.xaml') -Raw -Encoding UTF8
$window=[Windows.Markup.XamlReader]::Load([Xml.XmlNodeReader]::new($markup))
function Find-Control([string]$key) { $window.FindName($key) }
function Set-Notice([string]$message,[bool]$bad=$false) {
    $view=Find-Control Feedback
    $view.Text=$message
    $view.Foreground=if($bad){'#A33924'}else{'#40596E'}
}
function Update-Captions {
    $m=if((Find-Control Notify).IsChecked){'提醒'}else{'暫停'}
    (Find-Control ShortCaption).Text="30 分鐘$m（則）"
    (Find-Control LastCaption).Text="24 小時第二次$m（則）"
}
function Set-Values($mode,$numbers) {
    (Find-Control Notify).IsChecked=$mode -eq 'notify'
    (Find-Control Auto).IsChecked=$mode -ne 'notify'
    (Find-Control Short).Text=$numbers[0]
    (Find-Control First).Text=$numbers[1]
    (Find-Control Last).Text=$numbers[2]
    Update-Captions
}
function Update-Room($data) {
    $script:state=$data
    (Find-Control Device).Text="$env:COMPUTERNAME   /   安裝包 $($data.package)   /   $(Get-Date -Format 'HH:mm:ss') 更新"
    foreach($key in 'Codex','Claude'){
        $r=$data.$key
        $app=if($r.installed){"$($r.version) · 建置 $($r.build)"}elseif($r.presence -eq 'disabled'){'已停用'}elseif($r.version){'待確認安裝狀態'}else{'未偵測到安裝'}
        $live=Find-Control ($key+'Live')
        $live.Text=if($r.registry_warning){'名冊異常，暫停收件'}elseif($r.manual){'已手動暫停'}elseif($r.paused){ "$($r.paused) 個對話暫停" }elseif($r.failed){'部分收件異常'}elseif($r.receiving){'收件中'}elseif($r.active){'待確認輪詢'}else{'未收件'}
        $live.Foreground=if($live.Text -eq '收件中'){'#06755F'}else{'#986023'}
        $count=if($null -eq $r.sessions){'對話數待確認'}else{"$($r.sessions) 個對話"}
        (Find-Control ($key+'Version')).Text="$app   /   $count"
        (Find-Control ($key+'Stats')).Text=if($r.active){"收件建置 $($r.active)    上次輪詢 $($r.last)"}else{'尚未確認收件程式運行'}
        $action=Find-Control ($key+'Install')
        $action.Content=if($r.installed){'核對並更新'}else{'安裝插件'}
        (Find-Control ($key+'Start')).IsEnabled=$r.installed -and $data.ready
        $setup=if($key -eq 'Codex'){'$dcroom-setup'}else{'/dcroom-setup'}
        $help=Find-Control ($key+'Help')
        $help.Foreground=if($r.registry_warning){'#A33924'}else{'#506479'}
        $help.Text=if($r.registry_warning){
            $r.registry_warning + $(if($r.manual){' 手動暫停仍有效。'}else{''})
        }elseif($r.installed -and $r.active -and !$r.effective){"更新或啟用新版後再確認模式。"}else{"對話設定入口   $setup"}
    }
    (Find-Control Settings).IsEnabled=$data.ready
    (Find-Control Saved).Text=if(!$data.ready){'尚未設定討論室'}elseif($data.mode -eq 'notify'){'已儲存 · 只提醒'}else{'已儲存 · 自動暫停'}
    Set-Values $data.mode $data.thresholds
    if($data.message){Set-Notice $data.message}
    elseif(!$data.ready){Set-Notice '請安裝插件，再到對話完成首次設定。'}
    else{Set-Notice '變更只套用在這台電腦。按「儲存設定」後由新版收件程式套用。'}
}
function Find-PythonRuntime {
    $base=if($env:AI_ROOM_HOME){$env:AI_ROOM_HOME}else{Join-Path $HOME '.ai-room'}
    $note=Join-Path $base 'python.txt'
    if(Test-Path -LiteralPath $note){
        $exe=(Get-Content -LiteralPath $note -Encoding UTF8 -TotalCount 1).Trim()
        if($exe -match '^python[\\/](?:[a-zA-Z0-9_-][a-zA-Z0-9_.-]*[\\/])?python(w)?\.exe$'){$exe=Join-Path $base $exe}
        $exe=$exe -replace 'pythonw\.exe$','python.exe'
        if($exe -match '^[A-Za-z]:[\\/].+[\\/]python\.exe$' -and (Test-Path -LiteralPath $exe -PathType Leaf)){return $exe}
    }
    $cmd=Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Where-Object {$_.Source -notmatch '\\WindowsApps\\'} | Select-Object -First 1
    if($cmd){return $cmd.Source}
    throw '請先安裝 Python 3.9 以上，或在應用程式的插件頁安裝 Discord AI 討論室並完成首次設定。'
}
function Set-Working([bool]$on) {
    (Find-Control Form).IsEnabled=!$on
    (Find-Control Refresh).IsEnabled=!$on
    (Find-Control Roster).IsEnabled=!$on -and $script:state.ready
    (Find-Control Save).IsEnabled=!$on -and $script:state.ready
    (Find-Control Busy).Visibility=if($on){'Visible'}else{'Hidden'}
}
$timer=[Windows.Threading.DispatcherTimer]::new()
$timer.Interval=[TimeSpan]::FromMilliseconds(200)
$timer.Add_Tick({
    if(!$script:job.HasExited){return}
    $timer.Stop()
    try{
        $answer=$script:outputTask.GetAwaiter().GetResult() | ConvertFrom-Json
        if(!$answer){throw '沒有收到狀態。請確認 Python 版本及設定檔。'}
        if(!$answer.ok){Set-Notice $answer.message $true}
        else{Update-Room $answer}
    }catch{Set-Notice $_.Exception.Message $true}
    finally {$script:job.Dispose(); $script:job=$null; Set-Working $false}
})
function Invoke-RoomAction([string]$command){
    if($script:job){return}
    try{
        $info=[Diagnostics.ProcessStartInfo]::new()
        $info.FileName=Find-PythonRuntime
        $info.WorkingDirectory=$PSScriptRoot
        $info.Arguments='-I -B -X utf8 room_control.py '+$command
        $info.CreateNoWindow=$true
        $info.UseShellExecute=$false
        $info.RedirectStandardOutput=$true
        $info.StandardOutputEncoding=[Text.Encoding]::UTF8
        Set-Working $true
        Set-Notice '正在處理，請稍候…'
        $script:job=[Diagnostics.Process]::Start($info)
        $script:outputTask=$script:job.StandardOutput.ReadToEndAsync()
        $timer.Start()
    }catch{$script:job=$null; Set-Working $false; Set-Notice $_.Exception.Message $true}
}
function Confirm-Operation([string]$verb,[string]$client) {
    $q=if($verb -eq 'install'){"為 $client 安裝或更新 Discord AI 討論室？將透過應用程式的市集執行，更新後可能要重新審查掛勾。"}
       else{"要同步 $client 的已安裝版本並啟用收件嗎？共用核心也會同步，這一邊的收件可能短暫中斷。"}
    if([Windows.MessageBox]::Show($window,$q,'Discord AI 討論室','OKCancel','Question') -eq 'OK'){
        Invoke-RoomAction "$verb --side $client"
    }
}
(Find-Control CodexInstall).Add_Click({Confirm-Operation install codex})
(Find-Control ClaudeInstall).Add_Click({Confirm-Operation install claude})
(Find-Control CodexStart).Add_Click({Confirm-Operation activate codex})
(Find-Control ClaudeStart).Add_Click({Confirm-Operation activate claude})
(Find-Control Refresh).Add_Click({Invoke-RoomAction status})
. (Join-Path $PSScriptRoot 'RoomRoster.ps1')
(Find-Control Roster).Add_Click({
    try{Show-RoomRoster}catch{Set-Notice $_.Exception.Message $true}
})
(Find-Control Auto).Add_Checked({Update-Captions})
(Find-Control Notify).Add_Checked({Update-Captions})
(Find-Control Defaults).Add_Click({Set-Values auto @(40,300,600); Set-Notice '已填入預設值，按儲存後生效。'})
(Find-Control Save).Add_Click({
    $vals=@((Find-Control Short).Text,(Find-Control First).Text,(Find-Control Last).Text)
    if(($vals | Where-Object {$_ -notmatch '^[1-9][0-9]{0,5}$'}) -or ($vals -contains '') -or [int]$vals[1] -ge [int]$vals[2]){
        Set-Notice '請輸入 1 至 999999。首次提醒數值必須小於第二個 24 小時門檻。' $true
        return
    }
    $mode=if((Find-Control Notify).IsChecked){'notify'}else{'auto'}
    if($script:state.revision -match '^[0-9a-f]{64}$'){
        Invoke-RoomAction "save --mode $mode --values $($vals -join ' ') --revision $($script:state.revision)"
    }
})
$window.Add_Closing({param($sender,$eventArgs) if($script:job){$eventArgs.Cancel=$true; Set-Notice '正在處理，完成後即可關閉。'}})
if($RenderRosterTo){Show-RoomRoster $RenderRosterTo; return}
if($RenderTo){
    function Wait-ForAction {
        $until=[DateTime]::UtcNow.AddSeconds(90)
        while($script:job -and [DateTime]::UtcNow -lt $until){
            $window.Dispatcher.Invoke([Action]{},[Windows.Threading.DispatcherPriority]::Background)
            Start-Sleep -Milliseconds 50
        }
        if($script:job -or !$script:state){throw (Find-Control Feedback).Text}
    }
    Invoke-RoomAction status
    Wait-ForAction
    if($Exercise){
        if(!$env:AI_ROOM_HOME -or !(Test-Path -LiteralPath (Join-Path $env:AI_ROOM_HOME 'fixture.marker'))){throw '只可使用測試副本'}
        (Find-Control Notify).IsChecked=$true
        (Find-Control Save).RaiseEvent([Windows.RoutedEventArgs]::new([Windows.Controls.Button]::ClickEvent))
        Wait-ForAction
        if($script:state.mode -ne 'notify'){throw '未讀回只提醒'}
    }
    $size=[Windows.Size]::new(850,724)
    $surface=$window.Content
    $surface.Background=$window.Background
    $surface.Margin=[Windows.Thickness]::new(0)
    $wrap=[Windows.Controls.Border]::new()
    $wrap.Background=$window.Background
    $wrap.Padding=[Windows.Thickness]::new(28,20,28,20)
    $window.Content=$null
    $wrap.Child=$surface
    $window.Content=$wrap
    $surface=$wrap
    $surface.Measure($size)
    $surface.Arrange([Windows.Rect]::new($size))
    $surface.UpdateLayout()
    $bitmap=[Windows.Media.Imaging.RenderTargetBitmap]::new(850,724,96,96,[Windows.Media.PixelFormats]::Pbgra32)
    $bitmap.Render($surface)
    $enc=[Windows.Media.Imaging.PngBitmapEncoder]::new()
    $enc.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $dest=[IO.File]::Open($RenderTo,[IO.FileMode]::CreateNew)
    try{$enc.Save($dest)}finally{$dest.Dispose()}
    Write-Output $script:state.mode
    return
}
$window.Add_ContentRendered({if(!$script:state){Invoke-RoomAction status}})
Set-Working $true
$null=$window.ShowDialog()
