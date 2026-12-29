# The display and write paths both use the objects from one roster snapshot.
# Dot-source in the dialog's scope so all WPF callbacks see the same state.
function Initialize-RosterBrowser {
    [xml]$schema=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'RoomRoster.xaml') -Raw -Encoding UTF8
    $panel=[Windows.Markup.XamlReader]::Load([Xml.XmlNodeReader]::new($schema))
    foreach($k in $window.Resources.Keys){$panel.Resources.Add($k,$window.Resources[$k])}
    $ui=@{job=$null; data=$null; timer=[Windows.Threading.DispatcherTimer]::new(); updating=$false}
    foreach($key in ('Reload When Body Loading Result Manage Search SearchHint ClearSearch Filter FilterHint ClearFilter '+
                    'ByTopic ByPerson IndexList EmptyIndex Matches EmptyMatches Joined Missing Pending All '+
                    'Who Details Selection Label Title Join Part Rename Publish Create').Split(' ')){
        $ui[$key]=$panel.FindName($key)
    }
    $states=[ordered]@{Joined='已加入'; Missing='未加入'; Pending='待確認'; All='全部'}
    $colors=@{Joined='#096A59'; Missing='#556C83'; Pending='#986023'}

    function Get-TopicName($topic) {
        if($ui.duplicateTitles.ContainsKey($topic.name)){return "$($topic.name) · $($topic.id)"}
        return $topic.name
    }
    function Set-RosterButtons {
        $person=$ui.person
        $local=[bool]$person.local
        $ui.Join.IsEnabled=$local -and $ui.Matches.SelectedItem.kind -eq 'Missing'
        $ui.Part.IsEnabled=$local -and $ui.Matches.SelectedItem.kind -eq 'Joined'
        $ui.Rename.IsEnabled=$local -and $ui.Label.Text.Trim() -and $ui.Label.Text.Trim() -cne $person.name
        $ui.Create.IsEnabled=$local -and $ui.Title.Text.Trim()
        $ui.Publish.IsEnabled=$local
        $ui.Label.IsEnabled=$local
        $ui.Title.IsEnabled=$local
    }
    function Select-RosterPair {
        $left=$ui.IndexList.SelectedItem.record
        $right=$ui.Matches.SelectedItem.record
        $p,$t=if($ui.ByTopic.IsChecked){$right,$left}else{$left,$right}
        $ui.topic=$t
        if($ui.person -ne $p){
            $ui.person=$p
            $ui.Title.Clear()
            $ui.Label.Text=if($p.local){$p.name}else{''}
        }
        $ui.Selection.Text=if(!$p){'選取本機名牌後即可管理。'}
            elseif(!$p.local){"遠端唯讀　名冊更新於 $($p.updated)"}
            elseif(!$t){"$($p.source)　請選取討論串。"}
            elseif(!$t.active){'此討論串暫時無法確認。'}
            else{"$($p.source)　$($p.name)"}
        $ui.Selection.ToolTip=$ui.Selection.Text
        Set-RosterButtons
    }
    function Set-RosterSearchHint($box,$hint,$clear,[string]$caption){
        $hint.Text=$caption
        $hint.Visibility=if($box.Text){'Collapsed'}else{'Visible'}
        $clear.Visibility=if($box.Text){'Visible'}else{'Collapsed'}
        [Windows.Automation.AutomationProperties]::SetName($box,$caption)
    }
    function Update-RosterMatches([switch]$SelectionChanged) {
        if($ui.updating){return}
        $ui.updating=$true
        try{
            $byTopic=$ui.ByTopic.IsChecked
            $caption=if($byTopic){'搜尋名牌或電腦'}else{'搜尋討論串名稱或編號'}
            Set-RosterSearchHint $ui.Filter $ui.FilterHint $ui.ClearFilter $caption
            $query=$ui.Filter.Text.Trim()
            $left=$ui.IndexList.SelectedItem.record
            $items=if($byTopic){$ui.data.rows}else{$ui.data.topics}
            $counts=@{Joined=0;Missing=0;Pending=0;All=0}
            $results=@(if($left){foreach($item in $items){
                $p,$t=if($byTopic){$item,$left}else{$left,$item}
                $member=$p.threads -contains $t.id
                # An unverified thread belongs only in the records that refer to it.
                if(!$t.active -and !$member){continue}
                $kind=if(!$t.active -or $p.unknown){'Pending'}elseif($member){'Joined'}else{'Missing'}
                $counts[$kind]++
                $counts.All++
                $detail=if($byTopic){$p.source}else{''}
                $hint=if($byTopic){"$($p.name) · $($p.source)"}else{"$($t.name) · $($t.id)"}
                $name=if($byTopic){$item.name}else{Get-TopicName $item}
                [pscustomobject]@{record=$item; name=$name; detail=$detail; hint=$hint
                    kind=$kind; state=$states[$kind]; color=$colors[$kind]}
            }})
            foreach($key in $states.Keys){
                $ui[$key].Content="$($states[$key])  $($counts[$key])"
            }
            $ui.Pending.Visibility=if($counts.Pending){'Visible'}else{'Collapsed'}
            if($SelectionChanged -and !$ui.All.IsChecked -and $counts.Pending -and $counts.Pending -eq $counts.All){
                $ui.Pending.IsChecked=$true
            }
            elseif($ui.Pending.IsChecked -and !$counts.Pending){$ui.Joined.IsChecked=$true}
            $tab=foreach($key in $states.Keys){if($ui[$key].IsChecked){$key}}
            $ui.Matches.ItemsSource=@($results | Where-Object {
                ($tab -eq 'All' -or $tab -eq $_.kind) -and
                $_.hint.IndexOf($query,[StringComparison]::OrdinalIgnoreCase) -ge 0
            })
            $ui.Matches.SelectedIndex=-1
            if($ui.Matches.Items.Count){$ui.Matches.ScrollIntoView($ui.Matches.Items[0])}
            $ui.EmptyMatches.Text=if($ui.Matches.Items.Count){''}
                elseif(!$left){'請從左邊選取要查詢的項目。'}
                elseif($query){'這個分類沒有符合搜尋的結果。'}
                elseif($tab -eq 'Joined'){'目前沒有已加入的項目。'}
                elseif($tab -eq 'Missing'){'目前沒有未加入的項目。'}
                else{'沒有可顯示的資料。'}
            $ui.Who.Text=if($left){$left.name}else{'未選取項目'}
            $ui.Who.ToolTip=$ui.Who.Text
            $ui.Details.Text=if(!$left -and $ui.IndexList.Items.Count){'原項目已變更，請從左邊重新選取。'}
                elseif(!$left){'請試試其他搜尋條件。'}
                elseif($byTopic -and !$left.active){'僅列出仍登記此編號的名牌。討論串狀態待確認。'}
                elseif($byTopic -and $left.id -eq 'main'){'主頻道的對話名牌'}
                elseif($byTopic){"對話名牌　·　討論串編號 $($left.id)"}
                elseif($left.unknown){"$($left.source)　遠端唯讀，名冊未提供加入資料。"}
                elseif(!$left.local){"$($left.source)　遠端唯讀　名冊更新於 $($left.updated)"}
                else{"$($left.source)　頻道與討論串"}
            if($query -and $left){$ui.Details.Text+="　符合 $($ui.Matches.Items.Count) 筆"}
        }finally{$ui.updating=$false}
        Select-RosterPair
    }
    function Update-RosterIndex($preferred=$null,[switch]$Refresh) {
        if($ui.updating){return}
        $ui.updating=$true
        try{
            $byTopic=$ui.ByTopic.IsChecked
            $caption=if($byTopic){'搜尋討論串名稱或編號'}else{'搜尋名牌或電腦'}
            Set-RosterSearchHint $ui.Search $ui.SearchHint $ui.ClearSearch $caption
            $query=$ui.Search.Text.Trim()
            $items=if($byTopic){$ui.data.topics}else{$ui.data.rows}
            # A refresh can remove or rename the target. Never silently switch to another one.
            $selected=if($Refresh){-1}else{0}
            $rows=@(foreach($item in $items){
                $hint=if($byTopic){"$($item.name) · $($item.id)"}else{"$($item.name) · $($item.source)"}
                if($hint.IndexOf($query,[StringComparison]::OrdinalIgnoreCase) -lt 0){continue}
                $detail=if(!$byTopic){$item.source}
                    elseif(!$item.active){'待確認'}
                    else{
                        $n=0
                        foreach($row in $ui.data.rows){if(!$row.unknown -and $row.threads -contains $item.id){$n++}}
                        "已加入 $n"
                    }
                $name=if($byTopic){Get-TopicName $item}else{$item.name}
                [pscustomobject]@{record=$item;name=$name;detail=$detail;hint=$hint}
            })
            if($preferred){
                for($i=0;$i -lt $rows.Count;$i++){
                    $r=$rows[$i].record
                    if(($byTopic -and $r.id -eq $preferred.id) -or
                       (!$byTopic -and $r.name -ceq $preferred.name -and $r.source -ceq $preferred.source)){
                        $selected=$i
                        break
                    }
                }
            }
            $ui.IndexList.ItemsSource=$rows
            $ui.IndexList.SelectedIndex=if($rows.Count){$selected}else{-1}
            if($ui.IndexList.SelectedIndex -ge 0){$ui.IndexList.ScrollIntoView($rows[$selected])}
            $ui.EmptyIndex.Text=if($rows.Count){''}elseif($query){'沒有符合搜尋的項目。'}else{'目前沒有資料。'}
        }finally{$ui.updating=$false}
        Update-RosterMatches -SelectionChanged
    }
    function Switch-RosterDirection {
        $preferred=$ui.Matches.SelectedItem.record
        $ui.updating=$true
        try{
            $ui.Search.Clear()
            $ui.Filter.Clear()
            if(!$preferred){$ui.Joined.IsChecked=$true}
        }finally{$ui.updating=$false}
        Update-RosterIndex $preferred
    }
    function Set-RosterData($answer){
        $preferred=$ui.IndexList.SelectedItem.record
        $refreshing=[bool]$ui.data
        $ui.data=$answer
        $ui.duplicateTitles=@{}
        foreach($group in ($answer.topics | Group-Object name)){
            if($group.Count -gt 1){$ui.duplicateTitles[$group.Name]=$true}
        }
        $ui.When.Text="$($answer.checked) 讀取　$($answer.rows.Count) 個對話　遠端資料請按「重新整理」更新"
        $ui.Title.Clear()
        Update-RosterIndex $preferred -Refresh:$refreshing
    }
    $ui.ByTopic.Add_Checked({Switch-RosterDirection})
    $ui.ByPerson.Add_Checked({Switch-RosterDirection})
    $ui.Search.Add_TextChanged({Update-RosterIndex $ui.IndexList.SelectedItem.record})
    $ui.Filter.Add_TextChanged({Update-RosterMatches})
    $ui.ClearSearch.Add_Click({$ui.Search.Clear()})
    $ui.ClearFilter.Add_Click({$ui.Filter.Clear()})
    $ui.IndexList.Add_SelectionChanged({Update-RosterMatches -SelectionChanged})
    $ui.Matches.Add_SelectionChanged({if(!$ui.updating){Select-RosterPair}})
    foreach($key in $states.Keys){$ui[$key].Add_Checked({Update-RosterMatches})}
    $ui.Label.Add_TextChanged({Set-RosterButtons})
    $ui.Title.Add_TextChanged({Set-RosterButtons})
}

function Initialize-RosterActions {
    . Initialize-RosterBrowser
    function Set-RosterBusy([bool]$busy) {
        if(!$panel.Content){
            (Find-Control Tabs).IsEnabled=!$busy
            (Find-Control Refresh).IsEnabled=!$busy
        }
        $ui.Reload.IsEnabled=!$busy
        $ui.Body.IsEnabled=!$busy -and [bool]$ui.data
        $ui.Loading.Visibility=if($busy){'Visible'}else{'Hidden'}
    }
    function Start-RosterReadWrite($request) {
        if($ui.job){return}
        Set-RosterBusy $true
        $ui.Result.Foreground='#40596E'
        $ui.Result.Text='正在核對本機名冊和 Discord…'
        try{
            $info=[Diagnostics.ProcessStartInfo]::new()
            $info.FileName=Find-PythonRuntime
            $info.WorkingDirectory=$PSScriptRoot
            $info.Arguments='-I -B -X utf8 room_roster.py'
            $info.UseShellExecute=$false
            $info.CreateNoWindow=$true
            $info.RedirectStandardInput=$true
            $info.RedirectStandardOutput=$true
            $info.StandardOutputEncoding=[Text.Encoding]::UTF8
            $ui.job=[Diagnostics.Process]::Start($info)
            $ui.task=$ui.job.StandardOutput.ReadToEndAsync()
            $bytes=[Text.Encoding]::UTF8.GetBytes(($request | ConvertTo-Json -Compress)+[char]10)
            try{$ui.job.StandardInput.BaseStream.Write($bytes,0,$bytes.Length)}finally{$ui.job.StandardInput.Close()}
            $ui.timer.Start()
        }catch{
            if($ui.job){$ui.job.Dispose(); $ui.job=$null}
            $ui.Result.Text=$_.Exception.Message
            $ui.Result.Foreground='#A33924'
            Set-RosterBusy $false
        }
    }
    function Confirm-RosterChange([string]$operation) {
        if($ui.job -or $ReadOnlyTest -or $preview -or !$ui[$operation].IsEnabled){return}
        $p=$ui.person
        $t=$ui.topic
        if(!$p.local){return}
        $req=@{action=$operation.ToLowerInvariant(); revision=$ui.data.revision; entry=$p.entry}
        $question=switch($operation){
            'Join' {$req.topic=$t.id; "讓「$($p.name)」加入「$($t.name)」($($t.id)) 並同步名冊？"}
            'Part' {$req.topic=$t.id; "讓「$($p.name)」退出「$($t.name)」($($t.id)) 並同步名冊？該串尚未領取的一般 AI 訊息將不再交付。新版仍可收到完整名牌點名。"}
            'Rename' {$req.text=$ui.Label.Text.Trim(); "將「$($p.name)」改名為「$($req.text)」並同步？舊名不會自動保留。其他串中只靠舊名點名的未讀訊息將不再交付。"}
            'Create' {$req.text=$ui.Title.Text.Trim(); "使用 $($p.source) 建立「$($req.text)」，所有能查看主頻道的成員都能看見。建立後需另外加入。確定建立？"}
            'Publish' {"將 $($p.source) 的所有已登記對話同步到共用名冊？"}
        }
        $dialogOwner=if($panel.Content){$panel}else{$window}
        if([Windows.MessageBox]::Show($dialogOwner,$question,'確認變更','OKCancel','Question','Cancel') -eq 'OK'){
            Start-RosterReadWrite $req
        }
    }
    $ui.timer.Interval=[TimeSpan]::FromMilliseconds(200)
    $ui.timer.Add_Tick({
        if(!$ui.job.HasExited){return}
        $ui.timer.Stop()
        try{
            $answer=$ui.task.GetAwaiter().GetResult() | ConvertFrom-Json
            if(!$answer){throw '未取得結果，請重新整理確認。'}
            if(!$answer.ok){throw $answer.message}
            Set-RosterData $answer
            $ui.Result.Text=(@($answer.message,$answer.warning) | Where-Object {$_}) -join '　'
            if($answer.warning -or $answer.message -match '未確認'){$ui.Result.Foreground='#986023'}
            if(!$ui.Result.Text){$ui.Result.Text='選擇本機對話及討論串後，可加入或退出。遠端對話請在所屬電腦上管理。'}
        }catch{
            $ui.Result.Text=$_.Exception.Message
            $ui.Result.Foreground='#A33924'
            $ui.IndexList.SelectedIndex=-1
            $ui.data=$null
            $ui.When.Text='畫面尚未更新，請按「重新整理」。'
        }finally{
            $ui.job.Dispose()
            $ui.job=$null
            Set-RosterBusy $false
        }
    })
    $ui.Reload.Add_Click({Start-RosterReadWrite @{action='refresh'}})
    foreach($button in 'Join','Part','Rename','Publish','Create'){
        $ui[$button].Add_Click({param($sender,$eventArgs) Confirm-RosterChange $sender.Name})
    }
    $panel.Add_Closing({param($sender,$eventArgs)
        if($ui.job){$eventArgs.Cancel=$true; $ui.Result.Text='正在核對資料，完成後即可關閉。'}
    })
}

function Show-RoomRoster([string]$preview) {
    . Initialize-RosterActions
    if(!$preview){$panel.Owner=$window}
    Start-RosterReadWrite @{action='refresh'}
    if(!$preview){$null=$panel.ShowDialog(); return}
    $until=[DateTime]::UtcNow.AddSeconds(90)
    while($ui.job -and [DateTime]::UtcNow -lt $until){
        $panel.Dispatcher.Invoke([Action]{},[Windows.Threading.DispatcherPriority]::Background)
        Start-Sleep -Milliseconds 50
    }
    if(!$ui.data -or $ui.job){throw $ui.Result.Text}
    # Exercise both directions on the same snapshot, without posting changes.
    foreach($mode in 'ByPerson','ByTopic'){
        $ui[$mode].IsChecked=$true
        $ui.All.IsChecked=$true
        foreach($left in $ui.IndexList.Items){
            $ui.IndexList.SelectedItem=$left
            foreach($right in $ui.Matches.Items){
                $ui.Matches.SelectedItem=$right
                $p=$ui.person
                $t=$ui.topic
                if(!$p -or !$t){throw '對話或討論串遺失'}
                if(!$p.local -and ($ui.Publish.IsEnabled -or $ui.Label.IsEnabled)){throw '遠端編輯未鎖定'}
                if($ui.Join.IsEnabled -ne ($p.local -and $t.active -and $p.threads -notcontains $t.id) -or
                   $ui.Part.IsEnabled -ne ($p.local -and $t.active -and $p.threads -contains $t.id)){throw '訂閱狀態不符'}
            }
        }
        $ui.Search.Text='no results - no tag'
        $ui.Search.Clear()
    }
    $ui.Joined.IsChecked=$true
    $ui.IndexList.SelectedIndex=0
    $size=[Windows.Size]::new($panel.Width,$panel.Height)
    $surface=$panel.Content
    $wrap=[Windows.Controls.Border]::new()
    $wrap.Background=$panel.Background
    $panel.Content=$null
    $wrap.Child=$surface
    $panel.Content=$wrap
    $surface=$wrap
    $surface.Measure($size)
    $surface.Arrange([Windows.Rect]::new($size))
    $surface.UpdateLayout()
    $bitmap=[Windows.Media.Imaging.RenderTargetBitmap]::new($size.Width,$size.Height,96,96,[Windows.Media.PixelFormats]::Pbgra32)
    $bitmap.Render($surface)
    $enc=[Windows.Media.Imaging.PngBitmapEncoder]::new()
    $enc.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $dest=[IO.File]::Open($preview,[IO.FileMode]::CreateNew)
    try{$enc.Save($dest)}finally{$dest.Dispose()}
    Write-Output $ui.When.Text
}
