param([switch]$ReadToken)

$ErrorActionPreference = 'Stop'
$credentialPath = Join-Path $PSScriptRoot 'bot.credential.xml'

function Read-DiscordTarget {
    $target = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'channel.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($field in @('guildId', 'channelId', 'expectedBotId')) {
        if ($target.$field -isnot [string] -or $target.$field -cnotmatch '^[0-9]{17,20}$') {
            throw "請先在 channel.json 填入有效的 $field。"
        }
    }
    return $target
}

if ($ReadToken) {
    $expectedTarget = Read-DiscordTarget
    $credential = Import-Clixml -LiteralPath $credentialPath
    if ($credential.UserName -cne $expectedTarget.expectedBotId) {
        throw 'Discord 憑證與 channel.json 設定的 Bot 身分不符。'
    }
    [Console]::Out.Write($credential.GetNetworkCredential().Password)
    exit
}

function Get-DiscordObject([string]$Route) {
    try {
        $body = Invoke-RestMethod -Uri "https://discord.com/api/v10$Route" -Headers $discordHeaders -Method Get -TimeoutSec 15 -MaximumRedirection 0 -UseBasicParsing -UserAgent 'DiscordBot (local-connect, 1.0)'
        return @{ status = 200; body = $body }
    } catch {
        $response = $_.Exception.Response
        $status = if ($response) { [int]$response.StatusCode } else { 0 }
        return @{ status = $status; body = $null }
    }
}

$tempCredential = $null
try {
    $target = Read-DiscordTarget
    $Host.UI.RawUI.WindowTitle = 'Discord Bot 設定'
    Write-Host "目標頻道 $($target.guildName) / #$($target.channelName)"
    Write-Host '使用 Discord Developer Portal 中 Bot 頁面的 Token。貼上時會遮蔽內容。'
    $secureToken = Read-Host '貼上 Bot Token 並按 Enter' -AsSecureString
    $token = [pscredential]::new('DiscordBot', $secureToken).GetNetworkCredential().Password
    if ($token -cnotmatch '^[A-Za-z0-9._-]{30,180}$') {
        throw 'Token 格式無效。請確認你複製的是 Bot 頁面的 Token。'
    }
    $discordHeaders = @{ Authorization = "Bot $token" }

    $bot = Get-DiscordObject '/users/@me'
    if ($bot.status -ne 200 -or $bot.body.bot -ne $true) {
        throw "Discord 無法驗證 Bot 憑證（HTTP $($bot.status)）。請確認 Token 與網路連線。"
    }

    if ("$($bot.body.id)" -cne "$($target.expectedBotId)") {
        throw '請使用 channel.json 所填 Bot 的 Token。'
    }

    $route = "/channels/$($target.channelId)"
    $discordChannel = Get-DiscordObject $route
    if ($discordChannel.status -in 403, 404) {
        $application = Get-DiscordObject '/oauth2/applications/@me'
        if ($application.status -ne 200 -or $application.body.id -notmatch '^[0-9]{17,20}$') {
            throw '無法取得此 Bot 的應用程式 ID。請用 Developer Portal 的 Installation 頁面將 Bot 加入目標伺服器。'
        }
        $inviteUrl = "https://discord.com/oauth2/authorize?client_id=$($application.body.id)&scope=bot&permissions=309237746752&guild_id=$($target.guildId)&disable_guild_select=true"
        Write-Host "請在瀏覽器授權將 Bot 安裝到 $($target.guildName)。"
        Start-Process -FilePath $inviteUrl
        Read-Host '完成授權後回到這個視窗並按 Enter' | Out-Null
        $discordChannel = Get-DiscordObject $route
    }

    if ($discordChannel.status -ne 200 -or
        "$($discordChannel.body.guild_id)" -ne "$($target.guildId)" -or
        "$($discordChannel.body.id)" -ne "$($target.channelId)") {
        throw "Bot 還無法開啟目標頻道（HTTP $($discordChannel.status)）。請確認該 Bot 已加入伺服器，並有查看頻道的權限。"
    }

    $credential = [pscredential]::new("$($bot.body.id)", $secureToken)
    $tempCredential = "$credentialPath.$([guid]::NewGuid().ToString('N')).tmp"
    $credential | Export-Clixml -LiteralPath $tempCredential
    if ([IO.File]::Exists($credentialPath)) {
        $previousCredential = "$tempCredential.before"
        try {
            [IO.File]::Replace($tempCredential, $credentialPath, $previousCredential)
        } finally {
            if ([IO.File]::Exists($previousCredential)) {
                [IO.File]::Delete($previousCredential)
            }
        }
    } else {
        [IO.File]::Move($tempCredential, $credentialPath)
    }

    Write-Host "已儲存 Bot $($bot.body.username) 的加密憑證，並確認它能查看 #$($target.channelName)。" -ForegroundColor Green
    Write-Host '回到 Codex 回覆「已授權」，即可驗證讀取訊息。'
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Yellow
    exit 1
} finally {
    $discordHeaders = $null
    $token = $null
    if ($tempCredential -and [IO.File]::Exists($tempCredential)) { [IO.File]::Delete($tempCredential) }
}
