#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <winsvc.h>
#include <shlobj.h>
#include <wchar.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define SERVICE_NAME L"AirShare"
#define BUFFER_SIZE 32768

static SERVICE_STATUS_HANDLE g_status_handle = NULL;
static SERVICE_STATUS g_service_status;
static HANDLE g_stop_event = NULL;
static HANDLE g_child = NULL;
static WCHAR g_service_dir[MAX_PATH * 4];
static WCHAR g_runtime_dir[MAX_PATH * 4];
static WCHAR g_pythonw[MAX_PATH * 4];
static WCHAR g_data_dir[MAX_PATH * 4];
static WCHAR g_downloads_dir[MAX_PATH * 4];
static WCHAR g_default_downloads_dir[MAX_PATH * 4];
static WCHAR g_receive_config_path[MAX_PATH * 4];
static WCHAR g_log_path[MAX_PATH * 4];
static FILETIME g_receive_config_time;

static void log_line(const WCHAR *format, ...) {
    WCHAR message[4096];
    WCHAR stamp[64];
    SYSTEMTIME local;
    va_list args;

    GetLocalTime(&local);
    swprintf(stamp, 64, L"%04d-%02d-%02d %02d:%02d:%02d ",
             local.wYear, local.wMonth, local.wDay,
             local.wHour, local.wMinute, local.wSecond);
    va_start(args, format);
    vswprintf(message, 4096, format, args);
    va_end(args);
    if (!g_log_path[0]) return;

    HANDLE file = CreateFileW(g_log_path, FILE_APPEND_DATA,
                              FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                              OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return;
    WCHAR combined[4352];
    _snwprintf(combined, 4352, L"%s%s\r\n", stamp, message);
    combined[4351] = L'\0';
    int bytes = WideCharToMultiByte(CP_UTF8, 0, combined, -1, NULL, 0, NULL, NULL);
    if (bytes > 0) {
        char *utf8 = (char *)calloc((size_t)bytes + 1, 1);
        if (utf8) {
            WideCharToMultiByte(CP_UTF8, 0, combined, -1, utf8, bytes, NULL, NULL);
            DWORD written = 0;
            WriteFile(file, utf8, (DWORD)strlen(utf8), &written, NULL);
            free(utf8);
        }
    }
    CloseHandle(file);
}

static void make_path(WCHAR *out, size_t capacity, const WCHAR *base, const WCHAR *suffix) {
    _snwprintf(out, capacity, L"%s\\%s", base, suffix);
    out[capacity - 1] = L'\0';
}

static void report_status(DWORD current_state, DWORD exit_code, DWORD wait_hint) {
    if (!g_status_handle) return;
    g_service_status.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
    g_service_status.dwCurrentState = current_state;
    g_service_status.dwControlsAccepted = (current_state == SERVICE_START_PENDING) ? 0 :
        (SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN | SERVICE_ACCEPT_PRESHUTDOWN);
    g_service_status.dwWin32ExitCode = exit_code;
    g_service_status.dwServiceSpecificExitCode = 0;
    g_service_status.dwCheckPoint = 0;
    g_service_status.dwWaitHint = wait_hint;
    SetServiceStatus(g_status_handle, &g_service_status);
}

static DWORD WINAPI control_handler(DWORD control, DWORD event_type, LPVOID event_data, LPVOID context) {
    (void)event_type;
    (void)event_data;
    (void)context;
    switch (control) {
        case SERVICE_CONTROL_STOP:
        case SERVICE_CONTROL_SHUTDOWN:
        case SERVICE_CONTROL_PRESHUTDOWN:
            report_status(SERVICE_STOP_PENDING, NO_ERROR, 5000);
            if (g_stop_event) SetEvent(g_stop_event);
            return NO_ERROR;
        case SERVICE_CONTROL_INTERROGATE:
            report_status(g_service_status.dwCurrentState, NO_ERROR, 0);
            return NO_ERROR;
        default:
            return ERROR_CALL_NOT_IMPLEMENTED;
    }
}

static void resolve_paths(void) {
    WCHAR module_path[MAX_PATH * 4];
    WCHAR program_data[MAX_PATH * 4];
    WCHAR public_dir[MAX_PATH * 4];

    GetModuleFileNameW(NULL, module_path, MAX_PATH * 4);
    WCHAR *slash = wcsrchr(module_path, L'\\');
    if (slash) *slash = L'\0';
    wcsncpy(g_service_dir, module_path, MAX_PATH * 4 - 1);

    _snwprintf(g_runtime_dir, MAX_PATH * 4, L"%s\\..\\runtime", g_service_dir);
    g_runtime_dir[MAX_PATH * 4 - 1] = L'\0';
    make_path(g_pythonw, MAX_PATH * 4, g_runtime_dir, L"pythonw.exe");

    if (!GetEnvironmentVariableW(L"ProgramData", program_data, MAX_PATH * 4)) {
        wcscpy(program_data, L"C:\\ProgramData");
    }
    make_path(g_data_dir, MAX_PATH * 4, program_data, L"AirShare");

    if (!GetEnvironmentVariableW(L"PUBLIC", public_dir, MAX_PATH * 4)) {
        wcscpy(public_dir, L"C:\\Users\\Public");
    }
    make_path(g_downloads_dir, MAX_PATH * 4, public_dir, L"AirShare");
    wcscpy(g_default_downloads_dir, g_downloads_dir);
    make_path(g_receive_config_path, MAX_PATH * 4, g_data_dir, L"receive-dir.txt");

    make_path(g_log_path, MAX_PATH * 4, g_data_dir, L"service.log");
}

static BOOL receive_config_timestamp(FILETIME *stamp) {
    WIN32_FILE_ATTRIBUTE_DATA data;
    if (!GetFileAttributesExW(g_receive_config_path, GetFileExInfoStandard, &data)) return FALSE;
    *stamp = data.ftLastWriteTime;
    return TRUE;
}

static BOOL path_is_under(const WCHAR *path, const WCHAR *root) {
    size_t length;
    if (!root || !root[0]) return FALSE;
    length = wcslen(root);
    if (_wcsnicmp(path, root, length) != 0) return FALSE;
    return path[length] == L'\0' || path[length] == L'\\';
}

static BOOL receive_path_is_forbidden(const WCHAR *path) {
    WCHAR windows[MAX_PATH * 4];
    WCHAR program_files[MAX_PATH * 4];
    WCHAR program_files_x86[MAX_PATH * 4];
    WCHAR program_data[MAX_PATH * 4];

    if (GetWindowsDirectoryW(windows, MAX_PATH * 4) > 0 && path_is_under(path, windows)) return TRUE;
    if (GetEnvironmentVariableW(L"ProgramFiles", program_files, MAX_PATH * 4) > 0 &&
        path_is_under(path, program_files)) return TRUE;
    if (GetEnvironmentVariableW(L"ProgramFiles(x86)", program_files_x86, MAX_PATH * 4) > 0 &&
        path_is_under(path, program_files_x86)) return TRUE;
    if (GetEnvironmentVariableW(L"ProgramData", program_data, MAX_PATH * 4) > 0 &&
        path_is_under(path, program_data)) return TRUE;
    // Never let the SYSTEM service use a drive root as the receive directory.
    if (path[0] && path[1] == L':' && (path[2] == L'\0' || (path[2] == L'\\' && path[3] == L'\0'))) return TRUE;
    return FALSE;
}

static BOOL load_receive_config(void) {
    HANDLE file;
    char buffer[32768];
    DWORD read = 0;
    int offset = 0;
    int length;
    WCHAR *text;
    WCHAR *start;
    WCHAR *end;
    WCHAR full[MAX_PATH * 4];

    file = CreateFileW(g_receive_config_path, GENERIC_READ,
                       FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                       OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) {
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    if (!ReadFile(file, buffer, sizeof(buffer) - 1, &read, NULL)) {
        CloseHandle(file);
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    CloseHandle(file);
    buffer[read] = '\0';
    if (read >= 3 && (unsigned char)buffer[0] == 0xEF &&
        (unsigned char)buffer[1] == 0xBB && (unsigned char)buffer[2] == 0xBF) {
        offset = 3;
    }
    length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                                 buffer + offset, (int)(read - (DWORD)offset), NULL, 0);
    if (length <= 0) {
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    text = (WCHAR *)calloc((size_t)length + 1, sizeof(WCHAR));
    if (!text) {
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS,
                        buffer + offset, (int)(read - (DWORD)offset), text, length);
    text[length] = L'\0';
    start = text;
    while (*start == L' ' || *start == L'\t' || *start == L'\r' || *start == L'\n') start++;
    end = start + wcslen(start);
    while (end > start && (end[-1] == L' ' || end[-1] == L'\t' || end[-1] == L'\r' || end[-1] == L'\n')) end--;
    *end = L'\0';

    if (*start == L'\0' || start[0] == L'"' ||
        (start[1] != L':' && start[0] != L'\\')) {
        free(text);
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    if (!GetFullPathNameW(start, MAX_PATH * 4, full, NULL)) {
        free(text);
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    free(text);

    if (receive_path_is_forbidden(full)) {
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    if (SHCreateDirectoryExW(NULL, full, NULL) != ERROR_SUCCESS &&
        GetFileAttributesW(full) == INVALID_FILE_ATTRIBUTES) {
        wcscpy(g_downloads_dir, g_default_downloads_dir);
        return FALSE;
    }
    wcscpy(g_downloads_dir, full);
    return TRUE;
}

static void ensure_directories(void) {
    SHCreateDirectoryExW(NULL, g_data_dir, NULL);
    SHCreateDirectoryExW(NULL, g_downloads_dir, NULL);
}

static void close_child(void) {
    if (g_child) {
        DWORD code = 0;
        if (GetExitCodeProcess(g_child, &code) && code == STILL_ACTIVE) {
            TerminateProcess(g_child, 0);
            WaitForSingleObject(g_child, 5000);
        }
        CloseHandle(g_child);
        g_child = NULL;
    }
}

static BOOL start_backend(void) {
    WCHAR command[BUFFER_SIZE];
    WCHAR log_message[BUFFER_SIZE];
    STARTUPINFOW startup;
    PROCESS_INFORMATION process;
    DWORD flags = CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT;

    _snwprintf(command, BUFFER_SIZE,
        L"\"%s\" -m airshare --no-browser --service-mode --home \"%s\" --downloads \"%s\" --parent-pid %lu",
        g_pythonw, g_data_dir, g_downloads_dir, (unsigned long)GetCurrentProcessId());
    command[BUFFER_SIZE - 1] = L'\0';

    ZeroMemory(&startup, sizeof(startup));
    startup.cb = sizeof(startup);
    ZeroMemory(&process, sizeof(process));

    BOOL started = CreateProcessW(g_pythonw, command, NULL, NULL, FALSE,
                                  flags, NULL, g_runtime_dir, &startup, &process);
    if (!started) {
        DWORD error = GetLastError();
        log_line(L"Could not start backend (error %lu): %s", (unsigned long)error, g_pythonw);
        return FALSE;
    }

    CloseHandle(process.hThread);
    g_child = process.hProcess;
    _snwprintf(log_message, BUFFER_SIZE, L"Backend started (pid %lu)", (unsigned long)process.dwProcessId);
    log_line(L"%s", log_message);
    return TRUE;
}

static VOID WINAPI service_main(DWORD argc, LPWSTR *argv) {
    (void)argc;
    (void)argv;
    int delay_seconds = 2;

    g_status_handle = RegisterServiceCtrlHandlerExW(SERVICE_NAME, control_handler, NULL);
    if (!g_status_handle) return;

    ZeroMemory(&g_service_status, sizeof(g_service_status));
    g_service_status.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
    g_service_status.dwCurrentState = SERVICE_START_PENDING;
    report_status(SERVICE_START_PENDING, NO_ERROR, 5000);

    g_stop_event = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!g_stop_event) {
        report_status(SERVICE_STOPPED, GetLastError(), 0);
        return;
    }

    resolve_paths();
    load_receive_config();
    ensure_directories();
    receive_config_timestamp(&g_receive_config_time);
    log_line(L"Service starting; runtime=%s data=%s downloads=%s", g_runtime_dir, g_data_dir, g_downloads_dir);

    if (GetFileAttributesW(g_pythonw) == INVALID_FILE_ATTRIBUTES) {
        log_line(L"Python runtime is missing: %s", g_pythonw);
    }

    report_status(SERVICE_RUNNING, NO_ERROR, 0);

    while (WaitForSingleObject(g_stop_event, 0) != WAIT_OBJECT_0) {
        if (!start_backend()) {
            WaitForSingleObject(g_stop_event, (DWORD)(delay_seconds * 1000));
            if (delay_seconds < 30) delay_seconds *= 2;
            continue;
        }
        delay_seconds = 2;

        HANDLE handles[2] = { g_child, g_stop_event };
        DWORD wait_result = WaitForMultipleObjects(2, handles, FALSE, 2000);
        if (wait_result == WAIT_OBJECT_0) {
            DWORD code = 0;
            GetExitCodeProcess(g_child, &code);
            log_line(L"Backend exited (code %lu); restarting", (unsigned long)code);
            CloseHandle(g_child);
            g_child = NULL;
            load_receive_config();
            receive_config_timestamp(&g_receive_config_time);
            if (WaitForSingleObject(g_stop_event, 3000) == WAIT_OBJECT_0) break;
        } else if (wait_result == WAIT_TIMEOUT) {
            FILETIME stamp;
            if (receive_config_timestamp(&stamp) &&
                CompareFileTime(&stamp, &g_receive_config_time) != 0) {
                log_line(L"Receive directory changed; restarting backend");
                close_child();
                load_receive_config();
                receive_config_timestamp(&g_receive_config_time);
                ensure_directories();
                log_line(L"Receive directory now: %s", g_downloads_dir);
            }
        } else {
            break;
        }
    }

    close_child();
    log_line(L"Service stopping");
    report_status(SERVICE_STOPPED, NO_ERROR, 0);
    CloseHandle(g_stop_event);
    g_stop_event = NULL;
}


static int print_error_and_fail(const WCHAR *action, DWORD error) {
    fwprintf(stderr, L"%s failed (error %lu)\n", action, (unsigned long)error);
    return 1;
}

static int install_service_command(void) {
    SC_HANDLE manager = OpenSCManagerW(NULL, NULL, SC_MANAGER_ALL_ACCESS);
    if (!manager) return print_error_and_fail(L"OpenSCManager", GetLastError());

    WCHAR module[MAX_PATH * 4];
    if (!GetModuleFileNameW(NULL, module, MAX_PATH * 4)) {
        CloseServiceHandle(manager);
        return print_error_and_fail(L"GetModuleFileName", GetLastError());
    }
    WCHAR binary[MAX_PATH * 4 + 4];
    _snwprintf(binary, MAX_PATH * 4 + 4, L"\"%s\"", module);
    binary[MAX_PATH * 4 + 3] = L'\0';

    SC_HANDLE service = OpenServiceW(manager, SERVICE_NAME, SERVICE_ALL_ACCESS);
    if (service) {
        SERVICE_STATUS status;
        ControlService(service, SERVICE_CONTROL_STOP, &status);
        DeleteService(service);
        CloseServiceHandle(service);
        Sleep(1200);
    }

    service = CreateServiceW(
        manager,
        SERVICE_NAME,
        SERVICE_NAME,
        SERVICE_ALL_ACCESS,
        SERVICE_WIN32_OWN_PROCESS,
        SERVICE_AUTO_START,
        SERVICE_ERROR_NORMAL,
        binary,
        NULL, NULL, NULL,
        L"LocalSystem",
        NULL
    );
    if (!service) {
        DWORD error = GetLastError();
        CloseServiceHandle(manager);
        return print_error_and_fail(L"CreateService", error);
    }

    SERVICE_DESCRIPTIONW description;
    description.lpDescription = (LPWSTR)L"AirShare 局域网文件传输后台服务";
    ChangeServiceConfig2W(service, SERVICE_CONFIG_DESCRIPTION, &description);

    SC_ACTION actions[3];
    actions[0].Type = SC_ACTION_RESTART;
    actions[0].Delay = 5000;
    actions[1].Type = SC_ACTION_RESTART;
    actions[1].Delay = 15000;
    actions[2].Type = SC_ACTION_RESTART;
    actions[2].Delay = 60000;
    SERVICE_FAILURE_ACTIONSW failure;
    ZeroMemory(&failure, sizeof(failure));
    failure.dwResetPeriod = 86400;
    failure.cActions = 3;
    failure.lpsaActions = actions;
    ChangeServiceConfig2W(service, SERVICE_CONFIG_FAILURE_ACTIONS, &failure);
    BOOL failure_flag = TRUE;
    ChangeServiceConfig2W(service, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, &failure_flag);

    if (!StartServiceW(service, 0, NULL)) {
        DWORD error = GetLastError();
        if (error != ERROR_SERVICE_ALREADY_RUNNING) {
            CloseServiceHandle(service);
            CloseServiceHandle(manager);
            return print_error_and_fail(L"StartService", error);
        }
    }

    CloseServiceHandle(service);
    CloseServiceHandle(manager);
    wprintf(L"AirShare service installed\n");
    return 0;
}

static int uninstall_service_command(void) {
    SC_HANDLE manager = OpenSCManagerW(NULL, NULL, SC_MANAGER_ALL_ACCESS);
    if (!manager) return print_error_and_fail(L"OpenSCManager", GetLastError());
    SC_HANDLE service = OpenServiceW(manager, SERVICE_NAME, SERVICE_ALL_ACCESS);
    if (!service) {
        DWORD error = GetLastError();
        CloseServiceHandle(manager);
        if (error == ERROR_SERVICE_DOES_NOT_EXIST) {
            wprintf(L"AirShare service is not installed\n");
            return 0;
        }
        return print_error_and_fail(L"OpenService", error);
    }

    SERVICE_STATUS status;
    ControlService(service, SERVICE_CONTROL_STOP, &status);
    for (int i = 0; i < 20; i++) {
        SERVICE_STATUS_PROCESS status_process;
        DWORD needed = 0;
        if (!QueryServiceStatusEx(service, SC_STATUS_PROCESS_INFO,
                                  (LPBYTE)&status_process, sizeof(status_process), &needed)) {
            break;
        }
        if (status_process.dwCurrentState == SERVICE_STOPPED) break;
        Sleep(500);
    }
    if (!DeleteService(service)) {
        DWORD error = GetLastError();
        if (error != ERROR_SERVICE_MARKED_FOR_DELETE) {
            CloseServiceHandle(service);
            CloseServiceHandle(manager);
            return print_error_and_fail(L"DeleteService", error);
        }
    }
    CloseServiceHandle(service);
    CloseServiceHandle(manager);
    wprintf(L"AirShare service removed\n");
    return 0;
}

int wmain(int argc, WCHAR **argv) {
    if (argc > 1 && _wcsicmp(argv[1], L"--install") == 0) {
        return install_service_command();
    }
    if (argc > 1 && _wcsicmp(argv[1], L"--uninstall") == 0) {
        return uninstall_service_command();
    }
    SERVICE_TABLE_ENTRYW table[] = {
        { (LPWSTR)SERVICE_NAME, service_main },
        { NULL, NULL }
    };

    if (!StartServiceCtrlDispatcherW(table)) {
        return ERROR_FAILED_SERVICE_CONTROLLER_CONNECT;
    }
    return 0;
}
