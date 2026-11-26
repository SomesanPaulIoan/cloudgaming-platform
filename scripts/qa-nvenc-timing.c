/* NVIDIA SDK diagnostic adapter for a disposable QA guest. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>

#include <nvEncodeAPI.h>

static pthread_once_t load_once = PTHREAD_ONCE_INIT;
typedef NVENCSTATUS (NVENCAPI *CreateInstance)(NV_ENCODE_API_FUNCTION_LIST *);
typedef NVENCSTATUS (NVENCAPI *GetMaxVersion)(uint32_t *);
static CreateInstance create_api;
static GetMaxVersion version_api;
static _Atomic(PNVENCENCODEPICTURE) real_encode;
static _Atomic(PNVENCLOCKBITSTREAM) real_lock;
static _Atomic(PNVENCMAPINPUTRESOURCE) real_map;
static _Atomic(PNVENCGETENCODEPRESETCONFIGEX) real_preset;
static _Atomic(PNVENCINITIALIZEENCODER) real_initialize;
static _Atomic(PNVENCRECONFIGUREENCODER) real_reconfigure;
static int use_p1;
static _Atomic unsigned printed;
static _Atomic int active_reported;

static void load_driver(void)
{
    const char *requested = getenv("PCG_QA_NVENC_P1");
    use_p1 = requested && strcmp(requested, "1") == 0;
    void *driver = dlopen("/usr/lib/x86_64-linux-gnu/libnvidia-encode.so.1", RTLD_NOW | RTLD_LOCAL);
    if (driver) {
        create_api = (CreateInstance)dlsym(driver, "NvEncodeAPICreateInstance");
        version_api = (GetMaxVersion)dlsym(driver, "NvEncodeAPIGetMaxSupportedVersion");
    }
}

static GUID preset(GUID codec, GUID requested, NV_ENC_TUNING_INFO tuning)
{
    if (tuning == NV_ENC_TUNING_INFO_ULTRA_LOW_LATENCY &&
            memcmp(&codec, &NV_ENC_CODEC_H264_GUID, sizeof(codec)) == 0 &&
            memcmp(&requested, &NV_ENC_PRESET_P3_GUID, sizeof(requested)) == 0)
        return NV_ENC_PRESET_P1_GUID;
    return requested;
}

static NVENCSTATUS NVENCAPI get_preset(void *encoder, GUID codec, GUID requested,
                                       NV_ENC_TUNING_INFO tuning, NV_ENC_PRESET_CONFIG *config)
{
    return atomic_load(&real_preset)(encoder, codec, preset(codec, requested, tuning), tuning, config);
}

static NVENCSTATUS NVENCAPI initialize(void *encoder, NV_ENC_INITIALIZE_PARAMS *params)
{
    GUID original = params->presetGUID;
    params->presetGUID = preset(params->encodeGUID, original, params->tuningInfo);
    NVENCSTATUS status = atomic_load(&real_initialize)(encoder, params);
    if (status == NV_ENC_SUCCESS && memcmp(&original, &params->presetGUID, sizeof(original)) != 0)
        fprintf(stderr, "PCG_QA_NVENC_TIMING H264 P1 initialized\n");
    params->presetGUID = original;
    return status;
}

static NVENCSTATUS NVENCAPI reconfigure(void *encoder, NV_ENC_RECONFIGURE_PARAMS *params)
{
    NV_ENC_INITIALIZE_PARAMS *settings = &params->reInitEncodeParams;
    GUID original = settings->presetGUID;
    settings->presetGUID = preset(settings->encodeGUID, original, settings->tuningInfo);
    NVENCSTATUS status = atomic_load(&real_reconfigure)(encoder, params);
    settings->presetGUID = original;
    return status;
}

static uint64_t timestamp(clockid_t clock)
{
    struct timespec t;
    if (clock_gettime(clock, &t))
        return 0;
    return (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
}

struct call_start {
    uint64_t wall;
    uint64_t cpu;
    struct rusage usage;
    int has_usage;
};

static struct call_start sample_call_start(void)
{
    struct call_start start;
    start.has_usage = getrusage(RUSAGE_THREAD, &start.usage) == 0;
    start.wall = timestamp(CLOCK_MONOTONIC);
    start.cpu = timestamp(CLOCK_THREAD_CPUTIME_ID);
    return start;
}

static void trace(const char *function, struct call_start start, NVENCSTATUS status)
{
    uint64_t end = timestamp(CLOCK_MONOTONIC);
    if (start.wall && end >= start.wall + UINT64_C(10000000) &&
            atomic_fetch_add(&printed, 1) < 600) {
        uint64_t cpu = timestamp(CLOCK_THREAD_CPUTIME_ID) - start.cpu;
        struct rusage usage;
        long voluntary = -1;
        long involuntary = -1;
        if (start.has_usage && getrusage(RUSAGE_THREAD, &usage) == 0) {
            voluntary = usage.ru_nvcsw - start.usage.ru_nvcsw;
            involuntary = usage.ru_nivcsw - start.usage.ru_nivcsw;
        }
        fprintf(stderr, "PCG_QA_NVENC_TIMING %s %" PRIu64 " %" PRIu64 " %" PRIu64 " %d %ld %ld\n",
                function, start.wall, end, cpu, status, voluntary, involuntary);
    }
}

static NVENCSTATUS NVENCAPI encode_picture(void *encoder, NV_ENC_PIC_PARAMS *params)
{
    struct call_start start = sample_call_start();
    NVENCSTATUS status = atomic_load(&real_encode)(encoder, params);
    trace("nvEncEncodePicture", start, status);
    return status;
}

static NVENCSTATUS NVENCAPI lock_bitstream(void *encoder, NV_ENC_LOCK_BITSTREAM *params)
{
    struct call_start start = sample_call_start();
    NVENCSTATUS status = atomic_load(&real_lock)(encoder, params);
    trace("nvEncLockBitstream", start, status);
    return status;
}

static NVENCSTATUS NVENCAPI map_input(void *encoder, NV_ENC_MAP_INPUT_RESOURCE *params)
{
    struct call_start start = sample_call_start();
    NVENCSTATUS status = atomic_load(&real_map)(encoder, params);
    trace("nvEncMapInputResource", start, status);
    return status;
}

NVENCSTATUS NVENCAPI NvEncodeAPIGetMaxSupportedVersion(uint32_t *version)
{
    pthread_once(&load_once, load_driver);
    return version_api ? version_api(version) : NV_ENC_ERR_NO_ENCODE_DEVICE;
}

NVENCSTATUS NVENCAPI NvEncodeAPICreateInstance(NV_ENCODE_API_FUNCTION_LIST *api)
{
    pthread_once(&load_once, load_driver);
    if (!create_api)
        return NV_ENC_ERR_NO_ENCODE_DEVICE;
    NVENCSTATUS status = create_api(api);
    if (status != NV_ENC_SUCCESS)
        return status;

    PNVENCENCODEPICTURE current_encode = NULL;
    PNVENCLOCKBITSTREAM current_lock = NULL;
    PNVENCMAPINPUTRESOURCE current_map = NULL;
    if (api->nvEncEncodePicture &&
            (atomic_compare_exchange_strong(&real_encode, &current_encode, api->nvEncEncodePicture)
             || current_encode == api->nvEncEncodePicture))
        api->nvEncEncodePicture = encode_picture;
    if (api->nvEncLockBitstream &&
            (atomic_compare_exchange_strong(&real_lock, &current_lock, api->nvEncLockBitstream)
             || current_lock == api->nvEncLockBitstream))
        api->nvEncLockBitstream = lock_bitstream;
    if (api->nvEncMapInputResource &&
            (atomic_compare_exchange_strong(&real_map, &current_map, api->nvEncMapInputResource)
             || current_map == api->nvEncMapInputResource))
        api->nvEncMapInputResource = map_input;
    if (api->nvEncLockBitstream == lock_bitstream && !atomic_exchange(&active_reported, 1))
        fprintf(stderr, "PCG_QA_NVENC_TIMING function table wrapped\n");
    if (use_p1 && api->nvEncGetEncodePresetConfigEx && api->nvEncInitializeEncoder &&
            api->nvEncReconfigureEncoder) {
        PNVENCGETENCODEPRESETCONFIGEX old_preset = NULL;
        PNVENCINITIALIZEENCODER old_initialize = NULL;
        PNVENCRECONFIGUREENCODER old_reconfigure = NULL;
        if ((atomic_compare_exchange_strong(&real_preset, &old_preset, api->nvEncGetEncodePresetConfigEx)
                || old_preset == api->nvEncGetEncodePresetConfigEx) &&
            (atomic_compare_exchange_strong(&real_initialize, &old_initialize, api->nvEncInitializeEncoder)
                || old_initialize == api->nvEncInitializeEncoder) &&
            (atomic_compare_exchange_strong(&real_reconfigure, &old_reconfigure, api->nvEncReconfigureEncoder)
                || old_reconfigure == api->nvEncReconfigureEncoder)) {
            api->nvEncGetEncodePresetConfigEx = get_preset;
            api->nvEncInitializeEncoder = initialize;
            api->nvEncReconfigureEncoder = reconfigure;
        }
    }
    return status;
}
