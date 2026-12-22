$ErrorActionPreference = 'Stop'
$temp = Join-Path $env:RUNNER_TEMP 'Nightbrew Installer Test'
$install = Join-Path $temp 'Installed App'
$profile = Join-Path $temp 'User Profile'
New-Item -ItemType Directory -Force $temp | Out-Null

$setup = Resolve-Path 'dist/installer/NightbrewSetup.exe'
$installer = Start-Process $setup -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$install`"" -PassThru -Wait
if ($installer.ExitCode -ne 0) { throw "Installation failed ($($installer.ExitCode))" }

$exe = Join-Path $install 'Nightbrew.exe'
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Nightbrew\TradingAI.lnk'
if (!(Test-Path -LiteralPath $shortcut)) { throw 'TradingAI shortcut was not installed' }
$shell = New-Object -ComObject WScript.Shell
if ($shell.CreateShortcut($shortcut).TargetPath -ne $exe) { throw 'TradingAI shortcut has the wrong target' }

$env:LOCALAPPDATA = $profile
$stdout = Join-Path $temp 'desktop-stdout.log'
$stderr = Join-Path $temp 'desktop-stderr.log'
$app = Start-Process $exe -ArgumentList '--no-browser --port 19311' -WorkingDirectory $temp `
    -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
try {
    $base = 'http://127.0.0.1:19311'
    $status = $null
    for ($attempt = 0; $attempt -lt 45; $attempt++) {
        if ($app.HasExited) { throw "TradingAI exited during startup ($($app.ExitCode))" }
        try {
            $status = Invoke-RestMethod "$base/api/status" -TimeoutSec 2
            break
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (!$status -or $status.project -ne 'Nightbrew AI Trading Terminal' -or
        $status.configuration.live_trading_enabled -ne $false) {
        throw 'TradingAI did not start with Live disabled'
    }
    foreach ($route in '/', '/chart/', '/health/', '/research/') {
        $page = Invoke-WebRequest "$base$route" -TimeoutSec 10
        $chunk = [regex]::Match($page.Content, '/_next/static/[^" ]+\.js').Value
        if (!$chunk -or !(Invoke-WebRequest "$base$chunk" -TimeoutSec 10).Content) {
            throw "Browser assets are missing for $route"
        }
    }
    $market = Invoke-RestMethod "$base/api/market/candles?symbol=INVALID" `
        -SkipHttpErrorCheck -StatusCodeVariable marketCode -TimeoutSec 15
    if ($marketCode -ne 400 -or $market.detail.error -ne 'SYMBOL_INVALID') {
        throw 'Packaged market client did not load'
    }
    $agents = Invoke-RestMethod "$base/api/research/free/agents" -TimeoutSec 10
    if ($agents.assembled.Count -ne 5) { throw 'Packaged settings did not load the five model slots' }
    if (!(Test-Path (Join-Path $profile 'Nightbrew\.env'))) { throw 'User settings were not created' }
    Write-Host 'Installed TradingAI served the browser UI and API with Live disabled.'
} finally {
    if (!$app.HasExited) { Stop-Process -Id $app.Id }
    if (Test-Path $stderr) { Get-Content $stderr -Tail 20 }
}
