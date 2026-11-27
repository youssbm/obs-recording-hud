-- OBS Recording HUD launcher (Windows, macOS, Linux)
-- Starts the recording HUD (obs_hud.py, next to this file) every time OBS starts.
-- The HUD hides/shows with F9, closes by itself when OBS closes, and ignores a second launch.
obs = obslua

-- Filled in by install.py with the absolute path of the Python that has the HUD's packages.
-- (On Windows that is pythonw.exe, so no console window appears.) Falls back to PATH if missing.
local PYTHON = "__PYTHON__"

function script_description()
    return "<b>Recording HUD</b><br>Launches the on-screen recording HUD (F9 to show/hide) "
        .. "automatically whenever OBS starts. Needs the WebSocket server enabled "
        .. "(Tools &rarr; WebSocket Server Settings)."
end

local is_windows = package.config:sub(1, 1) == "\\"

local function file_exists(path)
    local f = io.open(path, "rb")
    if f then f:close() return true end
    return false
end

function script_load(settings)
    local dir = script_path()
    local py = PYTHON
    if is_windows then
        dir = dir:gsub("/", "\\")
        py = py:gsub("/", "\\")
    end
    if not file_exists(py) then
        py = is_windows and "pythonw" or "python3"
    end
    local hud = dir .. "obs_hud.py"
    if not file_exists(hud) then
        obs.script_log(obs.LOG_WARNING, "Recording HUD: " .. hud .. " not found")
        return
    end
    if is_windows then
        -- "start" detaches the HUD so OBS never waits for it
        os.execute('start "" /B "' .. py .. '" "' .. hud .. '"')
    else
        os.execute('"' .. py .. '" "' .. hud .. '" >/dev/null 2>&1 &')
    end
    obs.script_log(obs.LOG_INFO, "Recording HUD launched")
end
