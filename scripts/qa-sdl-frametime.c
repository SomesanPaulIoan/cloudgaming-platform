/* QA-only native SDL/OpenGL swap timing for the SuperTuxKart process. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef void (*swap_fn)(void *);
static swap_fn real_swap;
typedef int (*interval_fn)(int);
static FILE *samples;
static _Thread_local uint64_t previous;

__attribute__((constructor)) static void open_trace(void)
{
    real_swap = (swap_fn)dlsym(RTLD_NEXT, "SDL_GL_SwapWindow");
    const char *path = getenv("PCG_QA_OPENGL_TRACE");
    char executable[4096];
    ssize_t length = readlink("/proc/self/exe", executable, sizeof(executable) - 1);
    if (!path || length < 0)
        return;
    executable[length] = '\0';
    const char *name = strrchr(executable, '/');
    if (!name || strcmp(name + 1, "supertuxkart"))
        return;
    samples = fopen(path, "ax");
    if (samples)
        setvbuf(samples, NULL, _IOFBF, 32768);
}

static void record_swap(void)
{
    struct timespec time;
    if (!samples || clock_gettime(CLOCK_MONOTONIC, &time))
        return;
    uint64_t current = (uint64_t)time.tv_sec * 1000000000 + time.tv_nsec;
    if (previous)
        fprintf(samples, "%"PRIu64",%"PRIu64"\n", current, current - previous);
    previous = current;
}

int SDL_GL_SetSwapInterval(int interval)
{
    interval_fn set_interval = (interval_fn)dlsym(RTLD_NEXT, "SDL_GL_SetSwapInterval");
    if (!set_interval)
        return -1;
    return set_interval(samples && getenv("PCG_QA_RELAX_VSYNC") ? 0 : interval);
}

void SDL_GL_SwapWindow(void *window)
{
    if (!real_swap) {
        real_swap = (swap_fn)dlsym(RTLD_NEXT, "SDL_GL_SwapWindow");
        if (!real_swap)
            abort();
    }
    real_swap(window);
    record_swap();
}
