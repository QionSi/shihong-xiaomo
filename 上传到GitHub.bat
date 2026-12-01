@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Upload to GitHub

echo ==================================================
echo   Push this project to your GitHub repository
echo ==================================================
echo.
echo Before running, create an EMPTY repository:
echo   1. Open  https://github.com/new
echo   2. Name   shihong-xiaomo
echo   3. Do NOT add README / .gitignore / license
echo   4. Click "Create repository"
echo.
set /p GHUSER=Your GitHub username: 
if "%GHUSER%"=="" goto nouser

set /p GHREPO=Repository name [shihong-xiaomo]: 
if "%GHREPO%"=="" set "GHREPO=shihong-xiaomo"

git remote remove origin >nul 2>nul
git remote add origin "https://github.com/%GHUSER%/%GHREPO%.git"

echo.
echo Remote: https://github.com/%GHUSER%/%GHREPO%.git
echo A browser window will open for GitHub sign-in.
echo Approve it, then come back here.
echo.
git push -u origin main
if errorlevel 1 goto failed

echo.
echo [OK] Pushed.
echo      https://github.com/%GHUSER%/%GHREPO%
echo.
echo Optional: publish a release (auto-builds the exe on GitHub)
echo      git tag v1.0.0 ^&^& git push origin v1.0.0
echo.
pause
exit /b 0

:nouser
echo.
echo [ERROR] Username cannot be empty.
pause
exit /b 1

:failed
echo.
echo [FAILED] Common reasons:
echo   1. The repository does not exist yet - create it at https://github.com/new
echo   2. Wrong repository name - run again and type the exact name
echo   3. You cancelled the browser sign-in
echo   4. That account has no permission on the repository
pause
exit /b 1
