#Requires -RunAsAdministrator
# This initializer can format only the blank, serial-fenced Rig 2 QA volume.
$ErrorActionPreference = 'Stop'
$candidates = @(Get-Disk | Where-Object {
    -not $_.IsBoot -and -not $_.IsSystem -and $_.BusType -eq 'USB' -and
    $_.SerialNumber -match '^PCGQAGAMES01\s*$' -and $_.Size -eq 8GB
})
if ($candidates.Count -ne 1) { throw 'Expected one reviewed QA game disk.' }
$disk = $candidates[0]
if ($disk.PartitionStyle -eq 'RAW') {
    Initialize-Disk -Number $disk.Number -PartitionStyle GPT
    New-Partition -DiskNumber $disk.Number -UseMaximumSize -AssignDriveLetter |
        Format-Volume -FileSystem NTFS -NewFileSystemLabel 'PCG-QA-GAMES' -Confirm:$false | Out-Null
}
$volumes = @(Get-Partition -DiskNumber $disk.Number | Get-Volume -ErrorAction SilentlyContinue |
    Where-Object {$_.FileSystemLabel -eq 'PCG-QA-GAMES' -and $_.FileSystem -eq 'NTFS' -and $_.DriveLetter})
if ($volumes.Count -ne 1) { throw 'The reviewed NTFS game volume is not available.' }
$volume = $volumes[0]
New-Item -ItemType Directory -Path ($volume.DriveLetter + ':\SteamLibrary') -Force | Out-Null
@{letter=$volume.DriveLetter; filesystem=$volume.FileSystem; size_bytes=$volume.Size;
   free_bytes=$volume.SizeRemaining} | ConvertTo-Json -Compress
