/* Linux NVENC control with a deterministic NV12 sequence preloaded in CUDA memory. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>
#include <nvEncodeAPI.h>

enum { WIDTH = 1920, HEIGHT = 1080, PITCH = 2048, POOL = 32, FPS = 60 };
#define CHECK(call) do { int status = (call); if (status) { \
    fprintf(stderr, "%s failed: %d\n", #call, status); exit(1); } } while (0)
#define LOAD(library, symbol, type) \
    type symbol = (__typeof__(symbol))dlsym(library, #symbol); \
    if (!symbol) { fprintf(stderr, "Missing %s\n", #symbol); exit(1); }

typedef int (*cuda_init)(unsigned);
typedef int (*cuda_device)(int *, const char *);
typedef int (*cuda_context)(void **, unsigned, int);
typedef int (*cuda_destroy)(void *);
typedef int (*cuda_alloc)(uint64_t *, size_t);
typedef int (*cuda_copy)(uint64_t, const void *, size_t);
typedef int (*cuda_free)(uint64_t);
typedef NVENCSTATUS (NVENCAPI *nv_create)(NV_ENCODE_API_FUNCTION_LIST *);
typedef NVENCSTATUS (NVENCAPI *nv_version)(uint32_t *);

struct surface {
    uint64_t pointer;
    NV_ENC_REGISTERED_PTR registered;
    NV_ENC_INPUT_PTR mapped;
};

struct sample {
    uint64_t start, lateness, submit, lock, interval, submit_cpu, lock_cpu;
    long lock_voluntary, lock_involuntary;
};

static uint64_t now(clockid_t clock)
{
    struct timespec t;
    CHECK(clock_gettime(clock, &t));
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static void wait_until(uint64_t ns)
{
    struct timespec deadline = {ns / 1000000000, ns % 1000000000};
    int status;
    do {
        status = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL);
    } while (status == EINTR);
    CHECK(status);
}

static void fill(uint8_t *bytes, unsigned frame)
{
    memset(bytes, 128, PITCH * HEIGHT * 3 / 2);
    for (unsigned y = 0; y < HEIGHT; y++)
        for (unsigned x = 0; x < WIDTH; x++)
            bytes[y * PITCH + x] = 16 + (((x + frame * 11) ^ (y + frame * 7)) % 220);
}

int main(int argc, char **argv)
{
    if (argc != 4 || (strcmp(argv[3], "h264") && strcmp(argv[3], "hevc") && strcmp(argv[3], "av1"))) {
        fprintf(stderr, "Usage: nvenc-isolation PCI_BDF SECONDS {h264,hevc,av1}\n");
        return 2;
    }
    char *end;
    long seconds = strtol(argv[2], &end, 10);
    if (*end || seconds < 5 || seconds > 600)
        return 2;
    unsigned count = seconds * FPS;
    void *cuda = dlopen("libcuda.so.1", RTLD_NOW | RTLD_LOCAL);
    void *nvenc = dlopen("libnvidia-encode.so.1", RTLD_NOW | RTLD_LOCAL);
    if (!cuda || !nvenc) {
        fprintf(stderr, "%s\n", dlerror());
        return 1;
    }
    LOAD(cuda, cuInit, cuda_init);
    LOAD(cuda, cuDeviceGetByPCIBusId, cuda_device);
    LOAD(cuda, cuCtxCreate_v2, cuda_context);
    LOAD(cuda, cuCtxDestroy_v2, cuda_destroy);
    LOAD(cuda, cuMemAlloc_v2, cuda_alloc);
    LOAD(cuda, cuMemcpyHtoD_v2, cuda_copy);
    LOAD(cuda, cuMemFree_v2, cuda_free);
    LOAD(nvenc, NvEncodeAPICreateInstance, nv_create);
    LOAD(nvenc, NvEncodeAPIGetMaxSupportedVersion, nv_version);
    unsigned driver_api;
    CHECK(NvEncodeAPIGetMaxSupportedVersion(&driver_api));
    fprintf(stderr, "SDK headers %u.%u, driver NVENC API %u.%u\n",
            NVENCAPI_MAJOR_VERSION, NVENCAPI_MINOR_VERSION, driver_api >> 4, driver_api & 15);
    CHECK(cuInit(0));
    int device;
    CHECK(cuDeviceGetByPCIBusId(&device, argv[1]));
    void *context;
    CHECK(cuCtxCreate_v2(&context, 0, device));
    NV_ENCODE_API_FUNCTION_LIST api = {.version = NV_ENCODE_API_FUNCTION_LIST_VER};
    CHECK(NvEncodeAPICreateInstance(&api));
    NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS open = {
        .version = NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS_VER, .deviceType = NV_ENC_DEVICE_TYPE_CUDA,
        .device = context, .apiVersion = NVENCAPI_VERSION};
    void *encoder;
    CHECK(api.nvEncOpenEncodeSessionEx(&open, &encoder));
    GUID codec = !strcmp(argv[3], "h264") ? NV_ENC_CODEC_H264_GUID :
                 !strcmp(argv[3], "hevc") ? NV_ENC_CODEC_HEVC_GUID : NV_ENC_CODEC_AV1_GUID;
    NV_ENC_PRESET_CONFIG preset = {.version = NV_ENC_PRESET_CONFIG_VER,
                                   .presetCfg = {.version = NV_ENC_CONFIG_VER}};
    CHECK(api.nvEncGetEncodePresetConfigEx(encoder, codec, NV_ENC_PRESET_P3_GUID,
                                          NV_ENC_TUNING_INFO_ULTRA_LOW_LATENCY, &preset));
    NV_ENC_CONFIG *config = &preset.presetCfg;
    config->frameIntervalP = 1;
    config->gopLength = 120;
    config->rcParams.rateControlMode = NV_ENC_PARAMS_RC_CBR;
    config->rcParams.averageBitRate = 15000000;
    config->rcParams.vbvBufferSize = 250000;
    config->rcParams.vbvInitialDelay = 250000;
    config->rcParams.enableLookahead = 0;
    config->rcParams.zeroReorderDelay = 1;
    NV_ENC_INITIALIZE_PARAMS init = {
        .version = NV_ENC_INITIALIZE_PARAMS_VER, .encodeGUID = codec,
        .presetGUID = NV_ENC_PRESET_P3_GUID, .encodeWidth = WIDTH, .encodeHeight = HEIGHT,
        .darWidth = WIDTH, .darHeight = HEIGHT, .frameRateNum = FPS, .frameRateDen = 1,
        .enablePTD = 1, .tuningInfo = NV_ENC_TUNING_INFO_ULTRA_LOW_LATENCY, .encodeConfig = config};
    CHECK(api.nvEncInitializeEncoder(encoder, &init));
    struct surface surfaces[POOL];
    size_t size = PITCH * HEIGHT * 3 / 2;
    uint8_t *source = malloc(size);
    struct sample *samples = calloc(count, sizeof(*samples));
    if (!source || !samples)
        return 1;
    for (unsigned i = 0; i < POOL; i++) {
        struct surface *surface = &surfaces[i];
        fill(source, i);
        CHECK(cuMemAlloc_v2(&surface->pointer, size));
        CHECK(cuMemcpyHtoD_v2(surface->pointer, source, size));
        NV_ENC_REGISTER_RESOURCE reg = {
            .version = NV_ENC_REGISTER_RESOURCE_VER, .resourceType = NV_ENC_INPUT_RESOURCE_TYPE_CUDADEVICEPTR,
            .width = WIDTH, .height = HEIGHT, .pitch = PITCH, .resourceToRegister = (void *)(uintptr_t)surface->pointer,
            .bufferFormat = NV_ENC_BUFFER_FORMAT_NV12, .bufferUsage = NV_ENC_INPUT_IMAGE};
        CHECK(api.nvEncRegisterResource(encoder, &reg));
        surface->registered = reg.registeredResource;
        NV_ENC_MAP_INPUT_RESOURCE map = {.version = NV_ENC_MAP_INPUT_RESOURCE_VER,
                                         .registeredResource = surface->registered};
        CHECK(api.nvEncMapInputResource(encoder, &map));
        surface->mapped = map.mappedResource;
    }
    free(source);
    NV_ENC_CREATE_BITSTREAM_BUFFER bitstream = {.version = NV_ENC_CREATE_BITSTREAM_BUFFER_VER};
    CHECK(api.nvEncCreateBitstreamBuffer(encoder, &bitstream));
    uint64_t deadline = now(CLOCK_MONOTONIC), previous = 0;
    const uint64_t interval = 1000000000 / FPS;
    for (unsigned i = 0; i < count; i++) {
        wait_until(deadline);
        NV_ENC_PIC_PARAMS pic = {
            .version = NV_ENC_PIC_PARAMS_VER, .inputWidth = WIDTH, .inputHeight = HEIGHT, .inputPitch = PITCH,
            .inputBuffer = surfaces[i % POOL].mapped, .outputBitstream = bitstream.bitstreamBuffer,
            .bufferFmt = NV_ENC_BUFFER_FORMAT_NV12, .pictureStruct = NV_ENC_PIC_STRUCT_FRAME,
            .inputTimeStamp = i, .frameIdx = i};
        uint64_t start = now(CLOCK_MONOTONIC), start_cpu = now(CLOCK_THREAD_CPUTIME_ID);
        CHECK(api.nvEncEncodePicture(encoder, &pic));
        uint64_t submitted = now(CLOCK_MONOTONIC), submit_cpu = now(CLOCK_THREAD_CPUTIME_ID) - start_cpu;
        NV_ENC_LOCK_BITSTREAM lock = {.version = NV_ENC_LOCK_BITSTREAM_VER,
                                     .outputBitstream = bitstream.bitstreamBuffer};
        struct rusage before, after;
        CHECK(getrusage(RUSAGE_THREAD, &before));
        uint64_t lock_start = now(CLOCK_MONOTONIC);
        start_cpu = now(CLOCK_THREAD_CPUTIME_ID);
        CHECK(api.nvEncLockBitstream(encoder, &lock));
        uint64_t finished = now(CLOCK_MONOTONIC), lock_cpu = now(CLOCK_THREAD_CPUTIME_ID) - start_cpu;
        CHECK(getrusage(RUSAGE_THREAD, &after));
        if (!lock.bitstreamSizeInBytes || lock.outputTimeStamp != i) {
            fprintf(stderr, "Unexpected bitstream for frame %u\n", i);
            return 1;
        }
        CHECK(api.nvEncUnlockBitstream(encoder, bitstream.bitstreamBuffer));
        samples[i] = (struct sample){start, start - deadline, submitted - start, finished - lock_start,
                                     previous ? finished - previous : 0, submit_cpu, lock_cpu,
                                     after.ru_nvcsw - before.ru_nvcsw, after.ru_nivcsw - before.ru_nivcsw};
        previous = finished;
        deadline += interval;
        if (finished >= deadline)
            deadline = finished; /* Never compensate for a pause with a burst. */
    }
    CHECK(api.nvEncDestroyBitstreamBuffer(encoder, bitstream.bitstreamBuffer));
    for (unsigned i = 0; i < POOL; i++) {
        CHECK(api.nvEncUnmapInputResource(encoder, surfaces[i].mapped));
        CHECK(api.nvEncUnregisterResource(encoder, surfaces[i].registered));
        CHECK(cuMemFree_v2(surfaces[i].pointer));
    }
    CHECK(api.nvEncDestroyEncoder(encoder));
    CHECK(cuCtxDestroy_v2(context));
    puts("frame,start_ns,wake_ns,submit_ns,lock_ns,output_gap_ns,submit_cpu_ns,lock_cpu_ns,lock_voluntary,lock_involuntary");
    for (unsigned i = 0; i < count; i++) {
        const struct sample *s = &samples[i];
        printf("%u,%"PRIu64",%"PRIu64",%"PRIu64",%"PRIu64",%"PRIu64",%"PRIu64",%"PRIu64",%ld,%ld\n",
               i, s->start, s->lateness, s->submit, s->lock, s->interval, s->submit_cpu, s->lock_cpu,
               s->lock_voluntary, s->lock_involuntary);
    }
    free(samples);
}
