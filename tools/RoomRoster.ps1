function Show-RoomRoster([string]$preview) {
    [xml]$schema=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'RoomRoster.xaml') -Raw -Encoding UTF8
    $panel=[Windows.Markup.XamlReader]::Load([Xml.XmlNodeReader]::new($schema))
    foreach($k in $window.Resources.Keys){$panel.Resources.Add($k,$window.Resources[$k])}
    $ui=@{job=$null; data=$null; timer=[Windows.Threading.DispatcherTimer]::new()}
    foreach($k in 'Reload When Body Loading Result Search People Topics Label Title Who Details Join Part Rename Publish Create'.Split(' ')){
        $ui[$k]=$panel.FindName($k)
    }
    function Set-RosterButtons {
        $person=$ui.People.SelectedItem
        $topic=$ui.Topics.SelectedItem
        $local=[bool]$person.local
        $ui.Join.IsEnabled=$local -and $topic.active -and !$topic.mine
        $ui.Part.IsEnabled=$local -and $topic.active -and $topic.mine
        $ui.Rename.IsEnabled=$local -and $ui.Label.Text.Trim() -and $ui.Label.Text.Trim() -cne $person.name
        $ui.Create.IsEnabled=$local -and $ui.Title.Text.Trim()
        $ui.Publish.IsEnabled=$local
        $ui.Label.IsEnabled=$local
        $ui.Title.IsEnabled=$local
    }
    function Select-RosterPerson {
        $p=$ui.People.SelectedItem
        $ui.Title.Clear()
        $ui.Label.Text=if($p.local){$p.name}else{''}
        $ui.Who.Text=if($p){$p.name}else{'請選擇對話'}
        $ui.Details.Text=if(!$p){'從左側選擇要查看的對話。'}elseif($p.local){
            "$($p.source)　已加入 $($p.threads.Count) 個頻道或討論串。完整名牌點名依收件版本處理。"
        }else{"$($p.source)　遠端唯讀　名冊更新於 $($p.updated)"}
        $ui.Topics.ItemsSource=@(if($p){foreach($t in $ui.data.topics){
            $mine=$p.threads -contains $t.id
            if(!$t.active -and !$mine){continue}
            $state=if($p.unknown){'名冊未提供'}elseif(!$t.active){'待確認'}elseif($mine){'已加入'}else{'未加入'}
            [pscustomobject]@{name=$t.name;id=$t.id;active=$t.active;mine=$mine;state=$state}
        }})
        $ui.Topics.SelectedIndex=-1
        Set-RosterButtons
    }
    function Filter-RosterPeople {
        $query=$ui.Search.Text.Trim()
        $ui.People.ItemsSource=@($ui.data.rows | Where-Object {
            ($_.name+' '+$_.source).IndexOf($query,[StringComparison]::OrdinalIgnoreCase) -ge 0
        })
        $ui.People.SelectedIndex=if($ui.People.Items.Count){0}else{-1}
        Select-RosterPerson
    }
    function Set-RosterBusy([bool]$busy) {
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
        if($ui.job -or $preview -or !$ui[$operation].IsEnabled){return}
        $p=$ui.People.SelectedItem
        $t=$ui.Topics.SelectedItem
        $req=@{action=$operation.ToLowerInvariant(); revision=$ui.data.revision; entry=$p.entry}
        $question=switch($operation){
            'Join' {$req.topic=$t.id; "讓「$($p.name)」加入「$($t.name)」($($t.id)) 並同步名冊？"}
            'Part' {$req.topic=$t.id; "讓「$($p.name)」退出「$($t.name)」($($t.id)) 並同步名冊？該串尚未領取的一般 AI 訊息將不再交付。新版仍可收到完整名牌點名。"}
            'Rename' {$req.text=$ui.Label.Text.Trim(); "將「$($p.name)」改名為「$($req.text)」並同步？舊名不會自動保留。其他串中只靠舊名點名的未讀訊息將不再交付。"}
            'Create' {$req.text=$ui.Title.Text.Trim(); "使用 $($p.source) 建立「$($req.text)」，所有能查看主頻道的成員都能看見。建立後需另外加入。確定建立？"}
            'Publish' {"將 $($p.source) 的所有已登記對話同步到共用名冊？"}
        }
        if([Windows.MessageBox]::Show($panel,$question,'確認變更','OKCancel','Question','Cancel') -eq 'OK'){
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
            $ui.data=$answer
            $ui.When.Text="$($answer.checked) 讀取　$($answer.rows.Count) 個對話　遠端資料請按「重新整理」更新"
            $ui.Title.Clear()
            Filter-RosterPeople
            $ui.People.SelectedIndex=-1
            $ui.Result.Text=(@($answer.message,$answer.warning) | Where-Object {$_}) -join '　'
            if($answer.warning -or $answer.message -match '未確認'){$ui.Result.Foreground='#986023'}
            if(!$ui.Result.Text){$ui.Result.Text='選擇本機對話及討論串後，可加入或退出。遠端對話請在所屬電腦上管理。'}
        }catch{
            $ui.Result.Text=$_.Exception.Message
            $ui.Result.Foreground='#A33924'
            $ui.data=$null
            $ui.When.Text='畫面尚未更新，請按「重新整理」。'
        }finally{
            $ui.job.Dispose()
            $ui.job=$null
            Set-RosterBusy $false
        }
    })
    $ui.Reload.Add_Click({Start-RosterReadWrite @{action='refresh'}})
    $ui.Search.Add_TextChanged({Filter-RosterPeople})
    $ui.People.Add_SelectionChanged({Select-RosterPerson})
    $ui.Topics.Add_SelectionChanged({Set-RosterButtons})
    $ui.Label.Add_TextChanged({Set-RosterButtons})
    $ui.Title.Add_TextChanged({Set-RosterButtons})
    foreach($button in 'Join','Part','Rename','Publish','Create'){
        $ui[$button].Add_Click({param($sender,$eventArgs) Confirm-RosterChange $sender.Name})
    }
    $panel.Add_Closing({param($sender,$eventArgs)
        if($ui.job){$eventArgs.Cancel=$true; $ui.Result.Text='正在核對資料，完成後即可關閉。'}
    })
    if(!$preview){$panel.Owner=$window}
    Start-RosterReadWrite @{action='refresh'}
    if(!$preview){$null=$panel.ShowDialog(); return}
    $until=[DateTime]::UtcNow.AddSeconds(90)
    while($ui.job -and [DateTime]::UtcNow -lt $until){
        $panel.Dispatcher.Invoke([Action]{},[Windows.Threading.DispatcherPriority]::Background)
        Start-Sleep -Milliseconds 50
    }
    if(!$ui.data -or $ui.job){throw $ui.Result.Text}
    foreach($item in $ui.People.Items){
        $ui.People.SelectedItem=$item
        if(!$item.local -and ($ui.Publish.IsEnabled -or $ui.Label.IsEnabled)){throw '遠端編輯未鎖定'}
        foreach($topic in $ui.Topics.Items){
            $ui.Topics.SelectedItem=$topic
            if($ui.Join.IsEnabled -ne ($item.local -and $topic.active -and !$topic.mine) -or
               $ui.Part.IsEnabled -ne ($item.local -and $topic.active -and $topic.mine)){throw '訂閱狀態不符'}
        }
    }
    $ui.Search.Text='no results - no tag'
    $ui.Search.Clear()
    if($ui.People.Items.Count -ne $ui.data.rows.Count){throw '搜尋結果未復原'}
    $ui.People.SelectedIndex=0
    $ui.Topics.SelectedIndex=0
    $size=[Windows.Size]::new(910,735)
    $surface=$panel.Content
    $surface.Background=$panel.Background
    $surface.Measure($size)
    $surface.Arrange([Windows.Rect]::new($size))
    $surface.UpdateLayout()
    $bitmap=[Windows.Media.Imaging.RenderTargetBitmap]::new(910,735,96,96,[Windows.Media.PixelFormats]::Pbgra32)
    $bitmap.Render($surface)
    $enc=[Windows.Media.Imaging.PngBitmapEncoder]::new()
    $enc.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $dest=[IO.File]::Open($preview,[IO.FileMode]::CreateNew)
    try{$enc.Save($dest)}finally{$dest.Dispose()}
    Write-Output $ui.When.Text
}
