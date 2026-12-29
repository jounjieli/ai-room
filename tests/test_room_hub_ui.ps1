# In-process Windows PowerShell WPF acceptance. Real read-only checks, no keystrokes or posts.
param([Parameter(Mandatory)][string]$Evidence,[string]$ProjectDir)
$ErrorActionPreference='Stop'
$Evidence=[IO.Path]::GetFullPath($Evidence)
$null=[IO.Directory]::CreateDirectory($Evidence)
. (Join-Path $PSScriptRoot '../tools/RoomControl.ps1') -ReadOnlyTest
function Assert-State($ok,[string]$why){
    if(!$ok){throw "$why / $((Find-Control Feedback).Text)"}
}
function Invoke-ReadButton($b){
    Assert-State $b.IsEnabled 'disabled'
    $b.RaiseEvent([Windows.RoutedEventArgs]::new([Windows.Controls.Button]::ClickEvent))
}
function Wait-Check {
    $by=[DateTime]::UtcNow.AddSeconds(160)
    while(($ui.job -or $script:job) -and [DateTime]::UtcNow -lt $by){
        $window.Dispatcher.Invoke([Action]{},[Windows.Threading.DispatcherPriority]::Background)
        Start-Sleep -Milliseconds 50
    }
    Assert-State (!$ui.job -and !$script:job) 'timeout'
}
function Save-Panel([string]$label){
    $sz=[Windows.Size]::new(1090,740)
    $view=$window.Content
    $view.Measure($sz)
    $view.Arrange([Windows.Rect]::new($sz))
    $view.UpdateLayout()
    $bmp=[Windows.Media.Imaging.RenderTargetBitmap]::new(1090,740,96,96,[Windows.Media.PixelFormats]::Pbgra32)
    $bmp.Render($view)
    $encoder=[Windows.Media.Imaging.PngBitmapEncoder]::new()
    $encoder.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bmp))
    $dest=[IO.File]::Open((Join-Path $Evidence "$label.png"),[IO.FileMode]::CreateNew)
    try{$encoder.Save($dest)}finally{$dest.Dispose()}
}
function Check-Read([string]$side,[string]$what){
    if($script:job){
        Assert-State (!(Find-Control Form).IsEnabled -and !(Find-Control PickClaude).IsEnabled -and !(Find-Control Nav5).IsEnabled) "not locked $what"
    }
    Wait-Check
    $answer=$script:lastHub
    Assert-State ($script:appName -ceq $side -and (Find-Control PanelTitle).Text.StartsWith($side) -and $answer.ok -and $answer.state -notin 'blocked','stuck') "failed $side $what"
    Assert-State ((Find-Control Rows).Children.Count -gt 0) "empty $what"
    if($what -eq 'progress'){
        Assert-State $answer.finished "incomplete $side"
        Assert-State ((Find-Control Copy).Content.Contains($(if($side -eq 'Claude'){'/dcroom-setup'}else{'$dcroom-setup'}))) 'wrong panel shortcut'
    }
    if($what -eq 'compare'){Assert-State ($answer.state -eq 'done' -and !(Find-Control Options).Children.Count) 'stale actions'}
    $options=@($answer.actions|ForEach-Object {$_.op})
    if($what -like 'remove*'){
        foreach($opt in $answer.actions){
            if($opt.op -in 'removeApply','removePlan'){Assert-State ([bool]$opt.both -eq ($what -eq 'removeBoth')) 'wrong preview scope'}
        }
    }
    Write-Output "$side $what $($answer.state) rows=$($answer.rows.Count) options=$($options -join ',')"
    Save-Panel "$side-$what"
}
function Select-Page([int]$index){
    Assert-State (Find-Control "Nav$index").IsEnabled "navigation disabled $index"
    (Find-Control "Nav$index").IsChecked=$true
    Assert-State ($script:section -eq $index) "section $index"
}
function Switch-Target([string]$side){
    (Find-Control ('Pick'+$side)).IsChecked=$true
    Assert-State (!(Find-Control Options).Children.Count -and !(Find-Control Rows).Children.Count -and !$script:lastHub -and !(Find-Control GuildId).Text -and !(Find-Control WithManager).IsChecked) "stale options on $side"
}
function Read-Action([string]$side,[string]$key){
    Invoke-ReadButton (Find-Control $key)
    Check-Read $side $key
}
$wrapper=[Windows.Controls.Border]::new()
$wrapper.Background=$window.Background
$root=$window.Content
$window.Content=$null
$wrapper.Child=$root
$window.Content=$wrapper
Invoke-RoomAction status
Wait-Check
Assert-State ($script:state.ready -and $script:state.codex.installed -and $script:state.claude.installed) 'requires two configured plugins'
Write-Output "Overview package=$($script:state.package) mode=$($script:state.mode) collectors=$($script:state.codex.active),$($script:state.claude.active)"
Save-Panel 'overview'
if($ProjectDir){(Find-Control Project).Text=$ProjectDir}
Invoke-ReadButton (Find-Control ClaudeSetup)
Check-Read Claude progress
Select-Page 5
Check-Read Claude compare
Select-Page 3
Check-Read Claude wake
Read-Action Claude Helper
$preview=@((Find-Control Options).Children|Where-Object {$_.Tag.op -eq 'helperPlan' -and $_.Tag.value -eq 'off'})[0]
if($preview){
    Invoke-ReadButton $preview
    Wait-Check
    Assert-State ($script:lastHub.ok -and $script:hubOp -eq 'helperPlan' -and 'helperApply' -in $script:lastHub.actions.op) 'helper preview'
    Write-Output 'Helper stop preview only'
}
Select-Page 4
Check-Read Claude diagnose
Read-Action Claude Legacy
Select-Page 5
Wait-Check
Read-Action Claude RemovePlan
$opt=@((Find-Control Options).Children|Where-Object {$_.Tag.op -eq 'removePlan' -and $_.Tag.relay -eq 'keep'})[0]
if($opt){
    Invoke-ReadButton $opt
    Wait-Check
    Assert-State ($script:lastHub.ok -and $script:hubOp -eq 'removePlan' -and 'removeApply' -in $script:lastHub.actions.op) 'relay preview'
    Write-Output 'Removal with keep relay preview only'
}
Read-Action Claude RemoveBoth
Switch-Target Codex
Check-Read Codex compare
Read-Action Codex RemovePlan
Read-Action Codex RemoveBoth
Switch-Target Claude
Wait-Check
Assert-State ($script:lastHub.state -eq 'done' -and !(Find-Control Options).Children.Count) 'preview restored'
Switch-Target Codex
Wait-Check
Select-Page 4
Check-Read Codex diagnose
Read-Action Codex Legacy
Select-Page 3
Check-Read Codex wake
Read-Action Codex Helper
Select-Page 1
Check-Read Codex progress
(Find-Control GuildId).Text='123456789012345678'
(Find-Control WithManager).IsChecked=$true
Switch-Target Claude
Wait-Check
Select-Page 2
Wait-Check
Assert-State ($ui.data -and $ui.IndexList.Items.Count) "roster $($ui.Result.Text)"
$ui.ByTopic.IsChecked=$true
$ui.IndexList.SelectedIndex=0
$ui.Joined.IsChecked=$true
$joined=$ui.Matches.Items.Count
Save-Panel 'by-topic'
$ui.Missing.IsChecked=$true
$missing=$ui.Matches.Items.Count
$ui.All.IsChecked=$true
Assert-State (($joined+$missing) -le $ui.Matches.Items.Count) 'filters'
Write-Output "Roster loaded with $($ui.IndexList.Items.Count) topics, joined=$joined missing=$missing"
Select-Page 0
Wait-Check
Invoke-ReadButton (Find-Control CodexManage)
Check-Read Codex fromOverview
Assert-State ($script:section -eq 5 -and $script:hubOp -eq 'compare') 'quick switch version failed'
Select-Page 0
Wait-Check
Invoke-ReadButton (Find-Control ClaudeDiag)
Check-Read Claude fromOverview
Assert-State ($script:section -eq 4 -and $script:hubOp -eq 'diagnose') 'quick switch diagnostic failed'
Select-Page 3
Wait-Check
$script:state.revision='invalid'
(Find-Control Short).Text='123456'
Invoke-ReadButton (Find-Control Refresh)
Wait-Check
Assert-State ($script:state.revision -match '^[a-f0-9]{64}$' -and (Find-Control Short).Text -eq $script:state.thresholds[0] -and $script:hubOp -eq 'wake' -and $script:lastHub.ok) 'refresh failed'
Write-Output 'Both shortcuts, stale revision refresh and UI lock passed'
Write-Output "PASS"
