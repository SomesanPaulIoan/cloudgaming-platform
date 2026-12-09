#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d11.h>
#include <d3d11_1.h>
#include <dxgi1_3.h>
#include <dwmapi.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <string>
#include <thread>

#pragma comment(lib, "d3d11.lib")
#pragma comment(lib, "dxgi.lib")
#pragma comment(lib, "dwmapi.lib")

namespace {

constexpr wchar_t kWindowClass[] = L"CloudGamingQAPatternSwapchain";
constexpr wchar_t kWindowTitle[] = L"CloudGaming Native Direct3D11 Pattern";
constexpr UINT kMarkerOriginX = 24;
constexpr UINT kMarkerOriginY = 24;
constexpr UINT kMarkerCell = 80;
constexpr UINT kMarkerGap = 24;
uint32_t marker = 0;
bool marker_pending_present = false;

uint64_t QpcTimestamp() {
    LARGE_INTEGER value{};
    QueryPerformanceCounter(&value);
    return static_cast<uint64_t>(value.QuadPart);
}

struct Options {
    UINT width = 2560;
    UINT height = 1440;
    UINT duration_seconds = 45;
};

LRESULT CALLBACK WindowProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    if (message == WM_KEYDOWN && wparam == VK_F12 && !(lparam & (1LL << 30))) {
        marker = (marker + 1) & 0xff;
        marker_pending_present = true;
        std::printf("PCG_QA_MARKER_EVENT id=%u qpc=%llu\n", marker,
                    static_cast<unsigned long long>(QpcTimestamp()));
        std::fflush(stdout);
        return 0;
    }
    if (message == WM_CLOSE || message == WM_DESTROY) {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(window, message, wparam, lparam);
}

Options ParseOptions(int argc, wchar_t** argv) {
    Options options;
    for (int index = 1; index < argc; ++index) {
        if (std::wcscmp(argv[index], L"--width") == 0 && index + 1 < argc) {
            options.width = static_cast<UINT>(std::wcstoul(argv[++index], nullptr, 10));
        } else if (std::wcscmp(argv[index], L"--height") == 0 && index + 1 < argc) {
            options.height = static_cast<UINT>(std::wcstoul(argv[++index], nullptr, 10));
        } else if (std::wcscmp(argv[index], L"--seconds") == 0 && index + 1 < argc) {
            options.duration_seconds =
                static_cast<UINT>(std::wcstoul(argv[++index], nullptr, 10));
        }
    }
    if ((options.width != 1920 || options.height != 1080) &&
        (options.width != 2560 || options.height != 1440)) {
        std::fprintf(stderr, "Unsupported resolution %ux%u\n", options.width, options.height);
        std::exit(2);
    }
    options.duration_seconds = std::clamp<UINT>(options.duration_seconds, 5, 300);
    return options;
}

RECT FindTargetRect(UINT width, UINT height) {
    struct Search {
        UINT width;
        UINT height;
        RECT match{};
        bool found = false;
    } search{width, height};
    EnumDisplayMonitors(
        nullptr, nullptr,
        [](HMONITOR monitor, HDC, LPRECT, LPARAM context) -> BOOL {
            auto* search = reinterpret_cast<Search*>(context);
            MONITORINFO info{};
            info.cbSize = sizeof(info);
            if (GetMonitorInfoW(monitor, &info) &&
                static_cast<UINT>(info.rcMonitor.right - info.rcMonitor.left) == search->width &&
                static_cast<UINT>(info.rcMonitor.bottom - info.rcMonitor.top) == search->height) {
                search->match = info.rcMonitor;
                search->found = true;
                return FALSE;
            }
            return TRUE;
        },
        reinterpret_cast<LPARAM>(&search));
    if (search.found) {
        return search.match;
    }
    RECT fallback{0, 0, static_cast<LONG>(width), static_cast<LONG>(height)};
    return fallback;
}

HRESULT CreateDeviceAndSwapchain(HWND window, UINT width, UINT height,
                                 ID3D11Device** device,
                                 ID3D11DeviceContext** context,
                                 IDXGISwapChain** swapchain) {
    DXGI_SWAP_CHAIN_DESC description{};
    description.BufferDesc.Width = width;
    description.BufferDesc.Height = height;
    description.BufferDesc.RefreshRate.Numerator = 60;
    description.BufferDesc.RefreshRate.Denominator = 1;
    description.BufferDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    description.SampleDesc.Count = 1;
    description.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    description.BufferCount = 2;
    description.OutputWindow = window;
    description.Windowed = TRUE;
    description.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
    description.Flags = DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;

    const D3D_FEATURE_LEVEL levels[] = {D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0};
    D3D_FEATURE_LEVEL selected{};
    return D3D11CreateDeviceAndSwapChain(
        nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
        D3D11_CREATE_DEVICE_BGRA_SUPPORT | D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
        levels, static_cast<UINT>(std::size(levels)), D3D11_SDK_VERSION,
        &description, swapchain, device, &selected, context);
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    const Options options = ParseOptions(argc, argv);
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);

    WNDCLASSEXW window_class{};
    window_class.cbSize = sizeof(window_class);
    window_class.style = CS_OWNDC;
    window_class.lpfnWndProc = WindowProc;
    window_class.hInstance = GetModuleHandleW(nullptr);
    window_class.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    window_class.lpszClassName = kWindowClass;
    if (!RegisterClassExW(&window_class) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) {
        std::fprintf(stderr, "RegisterClassExW failed: %lu\n", GetLastError());
        return 1;
    }

    RECT target = FindTargetRect(options.width, options.height);
    HWND window = CreateWindowExW(
        WS_EX_TOPMOST, kWindowClass, kWindowTitle, WS_POPUP | WS_VISIBLE,
        target.left, target.top, options.width, options.height,
        nullptr, nullptr, window_class.hInstance, nullptr);
    if (!window) {
        std::fprintf(stderr, "CreateWindowExW failed: %lu\n", GetLastError());
        return 1;
    }
    SetWindowPos(window, HWND_TOPMOST, target.left, target.top, options.width, options.height,
                 SWP_SHOWWINDOW | SWP_FRAMECHANGED);
    ShowWindow(window, SW_SHOW);
    UpdateWindow(window);
    SetForegroundWindow(window);

    ID3D11Device* device = nullptr;
    ID3D11DeviceContext* context = nullptr;
    IDXGISwapChain* swapchain = nullptr;
    HRESULT result = CreateDeviceAndSwapchain(
        window, options.width, options.height, &device, &context, &swapchain);
    if (FAILED(result)) {
        std::fprintf(stderr, "D3D11CreateDeviceAndSwapChain failed: 0x%08lx\n",
                     static_cast<unsigned long>(result));
        DestroyWindow(window);
        return 1;
    }

    IDXGISwapChain2* swapchain2 = nullptr;
    HANDLE frame_latency_waitable = nullptr;
    if (SUCCEEDED(swapchain->QueryInterface(IID_PPV_ARGS(&swapchain2)))) {
        swapchain2->SetMaximumFrameLatency(1);
        frame_latency_waitable = swapchain2->GetFrameLatencyWaitableObject();
    }
    ID3D11DeviceContext1* context1 = nullptr;
    context->QueryInterface(IID_PPV_ARGS(&context1));

    ID3D11Texture2D* backbuffer = nullptr;
    ID3D11RenderTargetView* render_target = nullptr;
    result = swapchain->GetBuffer(0, IID_PPV_ARGS(&backbuffer));
    if (SUCCEEDED(result)) {
        result = device->CreateRenderTargetView(backbuffer, nullptr, &render_target);
    }
    if (FAILED(result)) {
        std::fprintf(stderr, "Render target creation failed: 0x%08lx\n",
                     static_cast<unsigned long>(result));
        if (backbuffer) backbuffer->Release();
        if (swapchain2) swapchain2->Release();
        swapchain->Release();
        context->Release();
        device->Release();
        DestroyWindow(window);
        return 1;
    }
    backbuffer->Release();

    const auto started = std::chrono::steady_clock::now();
    const auto deadline = started + std::chrono::seconds(options.duration_seconds);
    auto report_at = started;
    auto next_frame = started;
    uint64_t reported_frames = 0;
    uint64_t frames = 0;
    bool running = true;
    while (running) {
        MSG message{};
        while (PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE)) {
            if (message.message == WM_QUIT) {
                running = false;
                break;
            }
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
        if (!running) {
            break;
        }

        const auto now = std::chrono::steady_clock::now();
        if (now >= deadline) {
            break;
        }
        if (now < next_frame) {
            std::this_thread::sleep_for(std::min<std::chrono::steady_clock::duration>(
                next_frame - now, std::chrono::milliseconds(1)));
            continue;
        }

        if (frame_latency_waitable) {
            WaitForSingleObjectEx(frame_latency_waitable, 50, TRUE);
        }
        const float seconds = std::chrono::duration<float>(now - started).count();
        const float pulse = 0.5f + 0.5f * std::sin(seconds * 20.0f);
        const FLOAT color[4] = {
            0.04f + 0.45f * pulse,
            0.08f + 0.20f * (1.0f - pulse),
            0.55f - 0.35f * pulse,
            1.0f,
        };
        context->ClearRenderTargetView(render_target, color);
        if (context1) {
            const FLOAT strip[4] = {0.22f, 0.015f, 0.015f, 1.0f};
            const D3D11_RECT strip_rect{
                static_cast<LONG>(kMarkerOriginX - 8),
                static_cast<LONG>(kMarkerOriginY - 8),
                static_cast<LONG>(kMarkerOriginX + 8 * kMarkerCell +
                                  7 * kMarkerGap + 8),
                static_cast<LONG>(kMarkerOriginY + kMarkerCell + 8),
            };
            context1->ClearView(render_target, strip, &strip_rect, 1);
            for (UINT bit = 0; bit < 8; ++bit) {
                const bool set = (marker & (1u << bit)) != 0;
                const FLOAT white[4] = {0.94f, 0.94f, 0.94f, 1.0f};
                const FLOAT black[4] = {0.01f, 0.01f, 0.01f, 1.0f};
                const D3D11_RECT cell{
                    static_cast<LONG>(kMarkerOriginX +
                                      bit * (kMarkerCell + kMarkerGap)),
                    static_cast<LONG>(kMarkerOriginY),
                    static_cast<LONG>(kMarkerOriginX +
                                      bit * (kMarkerCell + kMarkerGap) +
                                      kMarkerCell),
                    static_cast<LONG>(kMarkerOriginY + kMarkerCell),
                };
                context1->ClearView(render_target, set ? white : black, &cell, 1);
            }
        }
        if (marker_pending_present) {
            std::printf("PCG_QA_MARKER_PRESENT id=%u qpc=%llu\n", marker,
                        static_cast<unsigned long long>(QpcTimestamp()));
            std::fflush(stdout);
            marker_pending_present = false;
        }
        swapchain->Present(1, 0);
        ++frames;

        next_frame += std::chrono::duration_cast<std::chrono::steady_clock::duration>(
            std::chrono::duration<double>(1.0 / 60.0));
        if (next_frame < now) {
            next_frame = now + std::chrono::milliseconds(1);
        }
        if (now - report_at >= std::chrono::seconds(1)) {
            const uint64_t interval_frames = frames - reported_frames;
            const auto elapsed = std::chrono::duration<double>(now - report_at).count();
            std::printf("frames=%llu elapsed=%.3f fps=%.3f\n",
                        static_cast<unsigned long long>(frames), elapsed,
                        interval_frames / elapsed);
            std::fflush(stdout);
            report_at = now;
            reported_frames = frames;
        }
    }

    render_target->Release();
    if (context1) context1->Release();
    if (swapchain2) swapchain2->Release();
    swapchain->Release();
    context->Release();
    device->Release();
    DestroyWindow(window);
    return 0;
}
