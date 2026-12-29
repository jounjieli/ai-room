# Run with powershell.exe -NoProfile -STA -File tests/test_room_roster_ui.ps1
# Real WPF selection events on a synthetic snapshot. Never start Python or write a registry.
param([string]$RenderDir)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase
$dir=Join-Path $PSScriptRoot '../tools'
[xml]$markup=Get-Content -LiteralPath (Join-Path $dir 'RoomControl.xaml') -Raw -Encoding UTF8
$window=[Windows.Markup.XamlReader]::Load([Xml.XmlNodeReader]::new($markup))
. (Join-Path $dir 'RoomRoster.ps1')
. Initialize-RosterBrowser
$script:checks=0
function Check($ok,[string]$what){
    if(!$ok){throw $what}
    $script:checks++
}
function Names {
    ($ui.Matches.Items | ForEach-Object {$_.name}) -join ','
}
function Capture([string]$name,[int]$w=950,[int]$h=652){
    $size=[Windows.Size]::new($w,$h)
    $surface=$panel.Content
    $surface.Background=$panel.Background
    $surface.Measure($size)
    $surface.Arrange([Windows.Rect]::new($size))
    $surface.UpdateLayout()
    Check ($ui.IndexList.ActualHeight -ge 60 -and $ui.Matches.ActualHeight -ge 60) "lists squeezed: $name"
    if(!$RenderDir){return}
    $bitmap=[Windows.Media.Imaging.RenderTargetBitmap]::new($w,$h,96,96,[Windows.Media.PixelFormats]::Pbgra32)
    $bitmap.Render($surface)
    $enc=[Windows.Media.Imaging.PngBitmapEncoder]::new()
    $enc.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $dest=[IO.File]::Open((Join-Path $RenderDir "$name.png"),[IO.FileMode]::Create)
    try{$enc.Save($dest)}finally{$dest.Dispose()}
}
$one='9000000000000000001'
$two='9000000000000000002'
$old='9000000000000000003'
$data=[pscustomobject]@{
    checked='10:07:30'
    topics=@(
        [pscustomobject]@{name='主頻道';id='main';active=$true}
        [pscustomobject]@{name='開發交流';id=$one;active=$true}
        [pscustomobject]@{name='開發交流';id=$two;active=$true}
        [pscustomobject]@{name='未確認 · '+$old;id=$old;active=$false}
    )
    rows=@(
        [pscustomobject]@{name='Codex-設計';source='本機 Codex';local=$true;threads=@('main',$one,$old);entry='d'}
        [pscustomobject]@{name='Claude-測試';source='本機 Claude';local=$true;threads=@($two);entry='t'}
        [pscustomobject]@{name='遠端-開發';source='LAB-codex';local=$false;threads=@($one);updated='01/01 10:00'}
        [pscustomobject]@{name='遠端-驗收';source='LAB-claude';local=$false;threads=@();unknown=$true;updated='01/02 10:00'}
    )
}
Set-RosterData $data
Check ($ui.ByTopic.IsChecked -and $ui.Joined.IsChecked -and (Names) -eq 'Codex-設計') 'main membership'
$ui.IndexList.SelectedIndex=1
Check ((Names) -eq 'Codex-設計,遠端-開發') 'joined labels on first of two identically named threads'
Check ($ui.IndexList.Items[1].name.Contains($one) -and $ui.IndexList.Items[2].name.Contains($two)) 'duplicate thread names are visibly disambiguated'
Check ($ui.Joined.Content -match '2$' -and $ui.Missing.Content -match '1$' -and $ui.Pending.Content -match '1$' -and $ui.All.Content -match '4$') 'classification totals'
$ui.Matches.SelectedIndex=0
Check ($ui.Part.IsEnabled -and !$ui.Join.IsEnabled -and $ui.topic.id -eq $one -and $ui.person.entry -eq 'd') 'correct local part target'
$ui.Matches.SelectedIndex=1
Check (!$ui.Join.IsEnabled -and !$ui.Part.IsEnabled -and !$ui.Publish.IsEnabled -and !$ui.Label.IsEnabled -and $ui.Selection.Text.Contains('01/01')) 'remote is read only and dated'
Capture 'by-thread'
$ui.Missing.IsChecked=$true
Check ((Names) -eq 'Claude-測試' -and !$ui.person -and !$ui.Part.IsEnabled) 'unknown is not missing, selection cleared'
$ui.Matches.SelectedIndex=0
Check ($ui.Join.IsEnabled -and !$ui.Part.IsEnabled -and $ui.person.entry -eq 't' -and $ui.topic.id -eq $one) 'correct join target'
$ui.Manage.IsExpanded=$true
Capture 'small' 754 501
$ui.Manage.IsExpanded=$false
$ui.Pending.IsChecked=$true
Check ((Names) -eq '遠端-驗收') 'unknown separated'
$ui.All.IsChecked=$true
$ui.Filter.Text='lab-'
Check ((Names) -eq '遠端-開發,遠端-驗收') 'search source ignores case'
$ui.Filter.Text='no match'
Check (!$ui.Matches.Items.Count -and !$ui.Join.IsEnabled -and $ui.EmptyMatches.Text) 'empty search clears actions'
$ui.ClearFilter.RaiseEvent([Windows.RoutedEventArgs]::new([Windows.Controls.Button]::ClickEvent))
Check ($ui.Matches.Items.Count -eq 4) 'clear filter'
$ui.Search.Text=$two
Check ($ui.topic.id -eq $two -and $ui.IndexList.Items.Count -eq 1) 'exact thread ID'
$ui.Joined.IsChecked=$true
Check ((Names) -eq 'Claude-測試') 'different members for same title'
$ui.Matches.SelectedIndex=0
$ui.ByPerson.IsChecked=$true
Check ($ui.person.entry -eq 't' -and $ui.Search.Text -eq '' -and $ui.Matches.Items.Count -eq 1 -and $ui.Matches.Items[0].record.id -eq $two) 'pivot to selected nameplate'
$ui.IndexList.SelectedIndex=0
Check ((Names) -eq "主頻道,開發交流 · $one") 'person joined'
$ui.Missing.IsChecked=$true
Check ($ui.Matches.Items.Count -eq 1 -and $ui.Matches.Items[0].record.id -eq $two) 'person missing'
$ui.Matches.SelectedIndex=0
Check ($ui.Join.IsEnabled -and !$ui.Part.IsEnabled -and $ui.topic.id -eq $two) 'person action'
Capture 'by-name'
$ui.Pending.IsChecked=$true
Check ($ui.Matches.Items.Count -eq 1 -and $ui.Matches.Items[0].record.id -eq $old) 'unverified shown separately'
$ui.Matches.SelectedIndex=0
Check (!$ui.Join.IsEnabled -and !$ui.Part.IsEnabled) 'unverified cannot be edited'
$ui.ByTopic.IsChecked=$true
Check ($ui.topic.id -eq $old -and (Names) -eq 'Codex-設計') 'unverified thread preserves references only'
$ui.Missing.IsChecked=$true
Check (!$ui.Matches.Items.Count -and $ui.Missing.IsChecked) 'no inferred non-members on inactive thread'
$ui.Search.Text='ZZZ'
Check (!$ui.IndexList.Items.Count -and !$ui.Matches.Items.Count -and !$ui.topic -and !$ui.person) 'empty index is safe'
$ui.Search.Clear()
$ui.IndexList.SelectedIndex=1
$ui.Joined.IsChecked=$true
$ui.Matches.SelectedIndex=0
$data.rows[0].threads=@('main')
Set-RosterData $data
Check ($ui.topic.id -eq $one -and (Names) -eq '遠端-開發' -and !$ui.Part.IsEnabled) 'refresh preserves thread, clears stale pair'
$ui.ByPerson.IsChecked=$true
$ui.Search.Text='驗收'
Check ($ui.Pending.IsChecked -and $ui.Matches.Items.Count -eq 3 -and !$ui.Label.IsEnabled) 'remote with unknown threads'
$ui.Search.Text='本機'
Check ($ui.IndexList.Items.Count -eq 2 -and $ui.Joined.IsChecked -and $ui.Pending.Visibility -eq 'Collapsed') 'no pending filter without pending data'
$ui.Filter.Text=$two
Check (!$ui.Matches.Items.Count -and !$ui.Join.IsEnabled) 'right search respects status'
$ui.Missing.IsChecked=$true
Check ($ui.Matches.Items.Count -eq 1 -and $ui.Matches.Items[0].record.id -eq $two) 'right search after switching filters'
$ui.Search.Clear()
$ui.IndexList.SelectedIndex=1
Check ($ui.person.entry -eq 't') 'select second local entry before rename'
$updated=$data | ConvertTo-Json -Depth 5 | ConvertFrom-Json
$updated.rows[1].name='Claude-新名牌'
$updated.rows[1].entry='new'
Set-RosterData $updated
Check ($ui.IndexList.SelectedIndex -eq -1 -and !$ui.person -and !$ui.Publish.IsEnabled -and !$ui.Label.IsEnabled) 'rename must not select another person'
$ui.ByTopic.IsChecked=$true
$ui.IndexList.SelectedIndex=2
$updated.topics=@($data.topics[0],$data.topics[1])
Set-RosterData $updated
Check (!$ui.topic -and !$ui.Matches.Items.Count -and !$ui.Join.IsEnabled) 'removed thread must not select main'
$ui.ByPerson.IsChecked=$true
$data.rows=@()
Set-RosterData $data
Check (!$ui.person -and !$ui.Rename.IsEnabled -and !$ui.Create.IsEnabled -and !$ui.Publish.IsEnabled) 'empty registry'
$ui.ByTopic.IsChecked=$true
Check ($ui.IndexList.Items.Count -eq 4 -and !$ui.Matches.Items.Count) 'topics with no nameplates'
Write-Output "WPF: $script:checks checks passed"
