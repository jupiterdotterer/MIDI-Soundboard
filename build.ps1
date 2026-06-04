# PowerShell script to build the Soundboard application into a standalone executable

Write-Host "Building Soundboard Executable..."

# We use --noconsole to prevent the command prompt from appearing
# We use --onefile to package it into a single clean executable
# We name it Soundboard
pyinstaller --noconsole --onefile --name "Soundboard" --icon "icon.ico" --add-data "icon.ico;." main.py

if ($LASTEXITCODE -eq 0) {
    Write-Host "Build complete! The executable is located in the 'dist' folder." -ForegroundColor Green
} else {
    Write-Host "Build failed with exit code $LASTEXITCODE." -ForegroundColor Red
}
