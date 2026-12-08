# Run on the laptop, from the Final folder:   .\tools\deploy_to_q.ps1
# Copies everything the Q needs into ~/bmo. If the Q's IP changed:   .\tools\deploy_to_q.ps1 -Ip 10.243.x.x
param([string]$Ip = "10.243.84.49")

$files = "q\main.py", "q\camera_feed.py", "q\llm_common.py", "q\persona.json", "q\quotes.json",
         "q\requirements.txt", "q\start_llm.sh", "q\start_bmo.sh"
foreach ($f in $files) { if (-not (Test-Path $f)) { Write-Host "missing $f (run this from the Final folder)"; exit 1 } }
scp @files "arduino@${Ip}:~/bmo/"
if ($LASTEXITCODE -ne 0) { Write-Host "scp failed (is the Q on, and is the IP right?)"; exit 1 }
ssh "arduino@$Ip" "sed -i 's/\r$//' ~/bmo/start_llm.sh ~/bmo/start_bmo.sh; chmod +x ~/bmo/start_llm.sh ~/bmo/start_bmo.sh"
Write-Host "`nCopied. Now:"
Write-Host "  Terminal B (ssh arduino@$Ip):  bash ~/bmo/start_llm.sh      <- wait for 'server is listening'"
Write-Host "  Terminal C (ssh arduino@$Ip):  bash ~/bmo/start_bmo.sh"
Write-Host "  Terminal A (laptop):           python tools\mqtt_test.py victor `"/status`" 20"
