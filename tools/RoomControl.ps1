param([string]$RenderTo, [switch]$Exercise, [string]$RenderRosterTo, [switch]$ReadOnlyTest)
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
        $app=if($r.installed){"$($r.version) · 建置 $($r.build)"}elseif($r.presence -eq 'disabled'){'已停用'}elseif($r.presence -eq 'absent'){'未安裝'}elseif($r.version){'待確認安裝狀態'}else{'未偵測到安裝'}
        $live=Find-Control ($key+'Live')
        $live.Text=if($r.registry_warning){'名冊異常，暫停收件'}elseif($r.manual){'已手動暫停'}elseif($r.paused){ "$($r.paused) 個對話暫停" }elseif($r.failed){'部分收件異常'}elseif($r.receiving){'收件中'}elseif($r.active){'待確認輪詢'}else{'未收件'}
        $live.Foreground=if($live.Text -eq '收件中'){'#06755F'}else{'#986023'}
        $count=if($null -eq $r.sessions){'對話數待確認'}else{"$($r.sessions) 個對話"}
        (Find-Control ($key+'Version')).Text="$app   /   $count"
        (Find-Control ($key+'Stats')).Text=if($r.active){"收件建置 $($r.active)    上次輪詢 $($r.last)"}else{'尚未確認收件程式運行'}
        $action=Find-Control ($key+'Install')
        $action.Content=if($r.installed){'核對並更新'}else{'安裝外掛'}
        (Find-Control ($key+'Start')).IsEnabled=$r.installed -and $r.can_activate
        $setup=if($key -eq 'Codex'){'$dcroom-setup'}else{'/dcroom-setup'}
        $help=Find-Control ($key+'Help')
        $help.Foreground=if($r.registry_warning){'#A33924'}else{'#506479'}
        $help.Text=if($r.registry_warning){
            $r.registry_warning + $(if($r.manual){' 手動暫停仍有效。'}else{''})
        }elseif($r.presence -eq 'disabled'){"請先在 $key 啟用外掛，再按「重新整理」。"}
        elseif(!$r.installed){'首次使用請按「查看設定」，從第 1 步安裝外掛。'}
        elseif(!$r.matches){'請按「管理版本」比對外掛與安裝包。'}
        elseif(!$r.can_activate){'請按「查看設定」確認進度，依提示繼續。'}
        elseif($r.active -and !$r.effective){"更新或啟用新版後再確認模式。"}else{"對話設定入口   $setup"}
    }
    (Find-Control Settings).IsEnabled=$data.ready
    (Find-Control Saved).Text=if(!$data.ready){'尚未設定討論室'}elseif($data.mode -eq 'notify'){'已儲存 · 只提醒'}else{'已儲存 · 自動暫停'}
    (Find-Control ModeInfo).Text=(Find-Control Saved).Text+'　　　30 分鐘 '+$data.thresholds[0]+' 則　／　24 小時 '+$data.thresholds[1]+'、'+$data.thresholds[2]+' 則'
    Set-Values $data.mode $data.thresholds
    if($data.message){Set-Notice $data.message}
    elseif(!$data.ready){Set-Notice '先選一個平台按「查看設定」，依右欄提示繼續。'}
    else{Set-Notice '只管理這台電腦。原本的對話設定面板仍可使用。'}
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
    (Find-Control Nav2).IsEnabled=!$on -and $script:state.ready
    (Find-Control Save).IsEnabled=!$on -and $script:state.ready
    (Find-Control Busy).Visibility=if($on){'Visible'}else{'Hidden'}
}
$timer=[Windows.Threading.DispatcherTimer]::new()
$timer.Interval=[TimeSpan]::FromMilliseconds(200)
$timer.Add_Tick({
    if(!$script:job.HasExited){return}
    $timer.Stop()
    $answer=$null
    try{
        $answer=$script:outputTask.GetAwaiter().GetResult() | ConvertFrom-Json
        if(!$answer){throw '沒有收到狀態。請確認 Python 版本及設定檔。'}
        if($script:pendingHub){Show-HubResult $answer}
        elseif(!$answer.ok){
            if($script:operation -in 'install','activate'){
                Reset-Results '外掛管理' $answer.message
                (Find-Control Summary).Foreground='#9B3922'
            }
            Set-Notice $answer.message $true
        }
        else{
            Update-Room $answer
            if($script:operation -in 'install','activate'){
                Reset-Results '外掛管理' $answer.message
            }
        }
    }catch{
        if($script:pendingHub){Reset-Results '未取得結果' '請先重新檢查目前狀態。'}
        elseif($script:operation -in 'install','activate'){Reset-Results '未取得結果' '請重新整理，核對安裝狀態。'}
        Set-Notice $_.Exception.Message $true
    }
    finally {
        $script:job.Dispose(); $script:job=$null; Set-Working $false
        if($script:reloadWake){
            $script:reloadWake=$false
            if($answer.ok){Request-HubAction @{op='wake'} '待命紀錄'}
        }
    }
})
function Invoke-RoomAction([string]$command,$request=$null){
    if($ReadOnlyTest -and $command -notin 'status','hub'){throw '測試模式禁止寫入'}
    if($script:job -or $ui.job){return}
    $script:pendingHub=[bool]$request
    $script:hubOp=$request.op
    $script:operation=$command.Split(' ')[0]
    try{
        $info=[Diagnostics.ProcessStartInfo]::new()
        $info.FileName=Find-PythonRuntime
        $info.WorkingDirectory=$PSScriptRoot
        if($request){
            $info.Arguments='-I -B -X utf8 room_hub.py'
            $info.RedirectStandardInput=$true
            $bytes=[Text.Encoding]::UTF8.GetBytes(($request | ConvertTo-Json -Compress)+[char]10)
        }else{$info.Arguments='-I -B -X utf8 room_control.py '+$command}
        $info.CreateNoWindow=$true
        $info.UseShellExecute=$false
        $info.RedirectStandardOutput=$true
        $info.StandardOutputEncoding=[Text.Encoding]::UTF8
        Set-Working $true
        Set-Notice '正在處理，請稍候…'
        $script:job=[Diagnostics.Process]::Start($info)
        $script:outputTask=$script:job.StandardOutput.ReadToEndAsync()
        if($request){
            try{$script:job.StandardInput.BaseStream.Write($bytes,0,$bytes.Length)}finally{$script:job.StandardInput.Close()}
        }
        $timer.Start()
    }catch{
        if($script:job){$script:job.Dispose();$script:job=$null}
        $script:reloadWake=$false
        if($request){Reset-Results '未取得結果' '請先重新檢查目前狀態。'}
        elseif($script:operation -in 'install','activate'){Reset-Results '未能啟動' $_.Exception.Message}
        Set-Working $false; Set-Notice $_.Exception.Message $true
    }
}
function Confirm-Operation([string]$verb,[string]$client) {
    if($ReadOnlyTest){throw '測試模式禁止寫入'}
    $q=if($verb -eq 'install'){"為 $client 安裝或更新 Discord AI 討論室？將透過應用程式的市集執行，更新後可能要重新審查掛勾。"}
       else{"要同步 $client 的已安裝版本並啟用收件嗎？共用核心也會同步，這一邊的收件可能短暫中斷。"}
    if([Windows.MessageBox]::Show($window,$q,'Discord AI 討論室','OKCancel','Question','Cancel') -eq 'OK'){
        Reset-Results '外掛管理' '處理中，請稍候…'
        Invoke-RoomAction "$verb --side $client"
    }
}
function Set-Visible([string]$key,[bool]$yes) {
    (Find-Control $key).Visibility=if($yes){'Visible'}else{'Collapsed'}
}
function Get-PanelCommand {
    if($script:hubSide -eq 'codex'){'$dcroom-setup'}else{'/dcroom-setup'}
}
function Copy-PanelCommand {
    try{
        $cmd=Get-PanelCommand
        [Windows.Clipboard]::SetText($cmd)
        Set-Notice "已複製 $cmd 。請在 $script:appName 的原對話貼上送出，登記或驗收該對話。"
    }catch{Set-Notice ('複製失敗，請在原對話輸入 '+(Get-PanelCommand)) $true}
}
function Open-DiscordPage([string]$url){
    if($url -cnotmatch '^https://discord\.com/(developers/applications|oauth2/authorize\?[a-zA-Z0-9&%._=+~-]+)$'){Set-Notice '請從原設定面板開啟連結。' $true;return}
    try{$null=[Diagnostics.Process]::Start($url)}catch{Set-Notice '無法開啟瀏覽器。' $true}
}
function Reset-Results([string]$title,[string]$message){
    $script:lastHub=$null
    (Find-Control PanelTitle).Text="$script:appName　/　$title"
    (Find-Control Rows).Children.Clear()
    (Find-Control Options).Children.Clear()
    (Find-Control Details).ScrollToTop()
    (Find-Control Summary).Foreground='#38536C'
    (Find-Control Summary).Text=$message
}
function Add-Fact([string]$label,[string]$value){
    $cell=[Windows.Controls.Border]::new()
    $cell.BorderThickness=[Windows.Thickness]::new(0,0,0,1)
    $cell.BorderBrush='#E7ECF1'
    $cell.Padding=[Windows.Thickness]::new(0,8,0,8)
    $line=[Windows.Controls.DockPanel]::new()
    $caption=[Windows.Controls.TextBlock]::new()
    $caption.Text=$label
    $caption.Width=146
    $caption.Padding=[Windows.Thickness]::new(0,0,12,0)
    $caption.Foreground='#52687D'
    $caption.TextWrapping='Wrap'
    $caption.VerticalAlignment='Top'
    $body=[Windows.Controls.TextBlock]::new()
    $body.Text=$value
    $body.TextWrapping='Wrap'
    $body.ToolTip=$value
    $null=$line.Children.Add($caption)
    $null=$line.Children.Add($body)
    $cell.Child=$line
    $null=(Find-Control Rows).Children.Add($cell)
}
function Add-HubOption($item){
    $b=[Windows.Controls.Button]::new()
    $b.Tag=$item
    $txt=[Windows.Controls.TextBlock]::new()
    $txt.Text=$item.label
    $txt.MaxWidth=256
    $txt.TextWrapping='Wrap'
    $b.Content=$txt
    $b.Margin=[Windows.Thickness]::new(0,0,6,7)
    if($item.op -in 'removeApply','legacyApply','relayDrop','tidy'){$b.Foreground='#9A4023';$b.Background='#FFF0E8'}
    $b.Add_Click({param($sender,$arg)
        $choice=$sender.Tag
        if($choice.op -eq 'link'){Open-DiscordPage $choice.link;return}
        if($choice.op -eq 'original'){Copy-PanelCommand;return}
        $request=@{}
        foreach($field in 'op','both','mark','manager','relay','value','revoked'){
            if($null -ne $choice.$field){$request[$field]=$choice.$field}
        }
        Request-HubAction $request $choice.label $choice.detail
    })
    $null=(Find-Control Options).Children.Add($b)
}
function Show-HubResult($answer){
    $summary=Find-Control Summary
    $summary.Text=$answer.message
    if(!$answer.ok -or $answer.state -in 'stuck','blocked'){$summary.Foreground='#9B3922'}
    elseif($answer.state -eq 'done'){$summary.Foreground='#076E62'}
    if($script:hubOp -eq 'compare'){
        (Find-Control ($script:appName+'Start')).IsEnabled=$answer.ok -and [bool]$answer.can_activate
    }
    if(!$answer.ok){Set-Notice $answer.message $true;return}
    if($script:hubOp -eq 'progress'){(Find-Control WithManager).IsChecked=[bool]$answer.managerDefault}
    if($null -ne $answer.finished){
        $status=if($answer.finished){'已完成'}elseif($answer.step){"請繼續第 $($answer.step) 步"}else{'待確認'}
        Add-Fact '設定進度' $status
    }
    foreach($r in $answer.rows){Add-Fact $r.label $r.value}
    if($answer.link){Add-HubOption @{label='開啟 Discord 邀請頁 ↗';op='link';link=$answer.link}}
    foreach($item in $answer.actions){Add-HubOption $item}
    $script:lastHub=$answer
    $time=Get-Date -Format 'HH:mm:ss'
    Set-Notice "$time 已讀取 $script:appName 結果。變更後可回總覽核對收件狀態。"
}
function Request-HubAction($req,[string]$caption,[string]$detail=''){
    if($script:job -or $ui.job){return}
    $req.side=$script:hubSide
    if($req.op -in 'progress','diagnose' -and $req.side -eq 'codex'){
        $req.project=(Find-Control Project).Text.Trim()
    }
    if($req.op -in 'useChannel','guild' -and $req.value -cnotmatch '^(https://(www\.)?discord\.com/channels/[0-9]{15,22}/[0-9]{15,22}/?|[0-9]{15,22})$'){
        Set-Notice '請輸入 Discord 頻道連結或數字編號。請勿貼金鑰。' $true
        return
    }
    if($req.op -in 'invite','start','check5','second','owner'){$req.withManager=[bool](Find-Control WithManager).IsChecked}
    if($req.op -notin 'startPlan','progress','diagnose','helper','invite','helperPlan','removePlan','legacy','compare','wake','watchRemoval'){
        if($ReadOnlyTest){throw '測試模式禁止寫入'}
        $who=if($req.both){'本機 Codex 和 Claude'}else{"本機 $script:appName"}
        $impact=switch($req.op){
            'token' {'開啟外掛原有的金鑰視窗，只有在該視窗確認後才儲存。'}
            'begin' {'建立或接續本機討論室設定。'}
            'second' {'核對沿用設定。必要時會由另一邊的機器人調整 Discord 頻道權限，讓這邊的機器人能查看頻道，並更新本機允許名單。'}
            'fresh' {"將放棄上一次未確認的操作（$($req.mark)），可能重新建立頻道、名冊或重送公告。請先在 Discord 核對，避免重複。"}
            'handover' {'讓外掛接手舊版設定，收件方式可能變更。'}
            'owner' {"將 Discord 使用者 $($req.value) 記為本人，請先核對編號。"}
            'switch' {'將變更本機機器人。請先核對原設定及新機器人。'}
            'private' {'從 python.org 下載外掛指定的 Python 並驗證，變更此電腦的共用執行環境。'}
            'repoint' {'兩邊共用 Python。此操作可能調整捷徑、排程與常駐程式，收件可能暫停。'}
            'repairShortcut' {'建立或修復本機開機啟動捷徑。'}
            'keep' {'加入自動重啟，允許外掛在收件程式退出後再啟動。'}
            'helperApply' {"會變更兩邊共用的常駐程式，斜線指令和名牌身分組可能中斷。目標為 $($req.value)。"}
            'tidy' {'將清理 Discord 上由舊機器人留下的指令。'}
            'removeApply' {'將依剛才預覽停止收件、移除外掛與所列資料。移除後可能無法復原。'}
            'legacyApply' {"將依預覽清理此項，請核對路徑。 "+$detail}
            'channel' {'將尋找或建立 Discord 頻道與名冊，可能送出公告。'}
            'useChannel' {"將使用 $($req.value) 建立或核對名冊，可能送出公告。"}
            'guild' {"將使用指定的伺服器。 $($req.value)"}
            'start' {"會啟動收件、設定開機啟動並可能透過 Discord 喚醒「$detail」。"}
            'check8' {"檢查啟動情形，可能透過 Discord 喚醒「$detail」。"}
            'relayDrop' {"將撤回機器人 $($req.value) 的轉送資格。"}
            'relayKeep' {"將保留機器人 $($req.value) 的轉送資格。"}
            default {'外掛將核對並記錄設定進度，可能連線 Discord。'}
        }
        if($req.withManager){$impact+=' 包含共用常駐程式。'}
        $q="$who　/　$caption"+[Environment]::NewLine+$impact
        if([Windows.MessageBox]::Show($window,$q,'確認變更','OKCancel','Question','Cancel') -ne 'OK'){return}
        $req.confirmed=$true
    }
    Reset-Results $caption '正在向本機外掛查詢…'
    Invoke-RoomAction 'hub' $req
}
function Show-Section {
    if($script:job -or $ui.job){return}
    $page=0
    foreach($i in 0..5){if((Find-Control "Nav$i").IsChecked){$page=$i}}
    $script:section=$page
    $script:appName=if((Find-Control PickClaude).IsChecked){'Claude'}else{'Codex'}
    $script:hubSide=$script:appName.ToLowerInvariant()
    $app=$script:appName
    $codex=$app -eq 'Codex'
    Set-Visible HomePage ($page -eq 0)
    Set-Visible RosterHost ($page -eq 2)
    Set-Visible Work ($page -notin 0,2)
    Set-Visible AppBar ($page -notin 0,2)
    Set-Visible ProjectBox $codex
    Set-Visible CodexActions $codex
    Set-Visible ClaudeActions (!$codex)
    Set-Visible SetupPage ($page -eq 1)
    Set-Visible WakePage ($page -eq 3)
    Set-Visible DiagPage ($page -eq 4)
    Set-Visible UpdatePage ($page -eq 5)
    (Find-Control MenuSize).Width=[Windows.GridLength]::new($(if($page -eq 3){54}else{42}),'Star')
    (Find-Control Menu).ScrollToTop()
    (Find-Control Scope).Text=if($page -eq 3){"待命紀錄屬於 $app，提醒設定兩邊共用。"}else{"目前選擇本機 $app"}
    (Find-Control Copy).Content='複製 '+(Get-PanelCommand)
    (Find-Control SetupHint).Text=if($codex){'安裝後請到 Codex「設定 → 掛勾」檢查信任。已有設定可先讀取進度。'}else{'安裝後請在 Claude Code 輸入 /reload-plugins。已有設定可先讀取進度。'}
    (Find-Control HookHint).Text=if($codex){'在 Codex「設定 → 掛勾」核對 PostToolUse、Stop、Interrupt。未指定資料夾時採用預設環境。'}else{'在 Claude Code 的原對話核對外掛與掛勾。更新後可用 /reload-plugins 重新載入。'}
    (Find-Control VersionHint).Text="比對 $app 安裝內容和這份本機安裝包。更新後請重新載入 App，並核對掛勾信任。"
    (Find-Control RemovePlan).Content="預覽只移除 $app"
    (Find-Control WakeTitle).Text="$app 收件與待命"
    foreach($key in 'GuildId','ChannelId'){(Find-Control $key).Clear()}
    (Find-Control WithManager).IsChecked=$false
    Reset-Results '' ''
    Set-Notice '只管理這台電腦。原本的對話設定面板仍可使用。'
    switch($page){
        0 {if($script:state){Invoke-RoomAction status}}
        1 {Request-HubAction @{op='progress'} '設定進度'}
        2 {Start-RosterReadWrite @{action='refresh'}}
        3 {Request-HubAction @{op='wake'} '待命紀錄'}
        4 {Request-HubAction @{op='diagnose'} '環境與收件'}
        5 {Request-HubAction @{op='compare'} '版本比對'}
    }
}
(Find-Control CodexInstall).Add_Click({Confirm-Operation install codex})
(Find-Control ClaudeInstall).Add_Click({Confirm-Operation install claude})
(Find-Control CodexStart).Add_Click({Confirm-Operation activate codex})
(Find-Control ClaudeStart).Add_Click({Confirm-Operation activate claude})
. (Join-Path $PSScriptRoot 'RoomRoster.ps1')
if($RenderRosterTo){Show-RoomRoster $RenderRosterTo;return}
. Initialize-RosterActions
$rosterContent=$panel.Content
$panel.Content=$null
$rosterContent.Margin=[Windows.Thickness]::new(0)
$rosterContent.Resources.MergedDictionaries.Add($panel.Resources)
(Find-Control RosterHost).Content=$rosterContent
$script:section=0
$script:appName='Codex'
$script:hubSide='codex'
(Find-Control Nav0).IsChecked=$true
foreach($name in 'Nav0','Nav1','Nav2','Nav3','Nav4','Nav5','PickClaude','PickCodex'){
    (Find-Control $name).Add_Checked({param($sender,$arg)
        # A shortcut selects its platform first. Only its page change should start a read.
        if($sender.Name.StartsWith('Pick') -and $script:section -eq 0){return}
        Show-Section
    })
}
foreach($client in 'Codex','Claude'){
    foreach($key in 'Setup','Diag','Manage'){
        (Find-Control ($client+$key)).Add_Click({param($sender,$arg)
            $which=if($sender.Name.StartsWith('Claude')){'Claude'}else{'Codex'}
            $next=switch($sender.Name.Substring($which.Length)){'Setup'{1} 'Diag'{4} 'Manage'{5}}
            (Find-Control ('Pick'+$which)).IsChecked=$true
            (Find-Control "Nav$next").IsChecked=$true
        })
    }
}
(Find-Control ToWake).Add_Click({(Find-Control Nav3).IsChecked=$true})
(Find-Control ToRoster).Add_Click({(Find-Control Nav2).IsChecked=$true})
(Find-Control Refresh).Add_Click({
    if($script:section -eq 2){Start-RosterReadWrite @{action='refresh'}}
    elseif($script:section -eq 0){Invoke-RoomAction status}
    elseif($script:section -eq 3){$script:reloadWake=$true; Reset-Results '待命紀錄' '正在讀取共用提醒…'; Invoke-RoomAction status}
    else{Show-Section}
})
(Find-Control SetupInstall).Add_Click({Confirm-Operation install $script:hubSide})
(Find-Control Copy).Add_Click({Copy-PanelCommand})
(Find-Control ToOriginal).Add_Click({Copy-PanelCommand})
(Find-Control Portal).Add_Click({Open-DiscordPage 'https://discord.com/developers/applications'})
(Find-Control Browse).Add_Click({
    Add-Type -AssemblyName System.Windows.Forms
    $picker=[System.Windows.Forms.FolderBrowserDialog]::new()
    $picker.ShowNewFolderButton=$false
    $picker.Description='選擇要核對掛勾的 Codex 專案'
    try{if($picker.ShowDialog() -eq 'OK'){(Find-Control Project).Text=$picker.SelectedPath}}finally{$picker.Dispose()}
})
(Find-Control Project).Add_TextChanged({if($script:section -eq 4){Reset-Results '專案已變更' '按「檢查環境與收件」核對新資料夾。'}})
foreach($key in 'Progress','Begin','Check1','Private','Guild','Check2','Token','Check4','Invite','Check5','Channel','Check6','Second','UseChannel','Start','Keep','Wake','Helper','Diagnose','Legacy','RepairShortcut','Repoint','Manager','RelayCheck','Compare','RemovePlan','RemoveBoth'){
    (Find-Control $key).Add_Click({param($sender,$arg)
        $key=$sender.Name
        $request=@{op=$key.Substring(0,1).ToLowerInvariant()+$key.Substring(1)}
        switch($key){
            'Start' {$request.op='startPlan'}
            'Manager' {$request.op='helper'}
            'Guild' {$request.value=(Find-Control GuildId).Text.Trim()}
            'UseChannel' {$request.value=(Find-Control ChannelId).Text.Trim()}
            'RemoveBoth' {$request.op='removePlan';$request.both=$true}
        }
        Request-HubAction $request $sender.Content
    })
}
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
$window.Add_Closing({param($sender,$eventArgs) if($script:job -or $ui.job){$eventArgs.Cancel=$true; Set-Notice '正在處理，完成後即可關閉。'}})
if($ReadOnlyTest){return}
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
    $size=[Windows.Size]::new(1090,780)
    $surface=$window.Content
    $surface.Background=$window.Background
    $surface.Margin=[Windows.Thickness]::new(0)
    $wrap=[Windows.Controls.Border]::new()
    $wrap.Background=$window.Background
    $wrap.Padding=[Windows.Thickness]::new(22,16,22,16)
    $window.Content=$null
    $wrap.Child=$surface
    $window.Content=$wrap
    $surface=$wrap
    $surface.Measure($size)
    $surface.Arrange([Windows.Rect]::new($size))
    $surface.UpdateLayout()
    $bitmap=[Windows.Media.Imaging.RenderTargetBitmap]::new(1090,780,96,96,[Windows.Media.PixelFormats]::Pbgra32)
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
