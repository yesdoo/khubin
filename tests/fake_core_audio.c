/* A stand-in for the few functions of Core Audio, Audio Queue Services and Core Foundation that khubin/ears/microphone_mac.py uses,
   so that it can be tried on Linux:   gcc -O1 -Wall -shared -fPIC -pthread -o fake_core_audio.so fake_core_audio.c

   The structures and numbers are those of the macOS 26.5 SDK (AudioHardwareBase.h, CoreAudioBaseTypes.h, AudioQueue.h). It behaves as the
   headers say, and is strict where the real one may forgive: a wrong size, an unknown property or a buffer enqueued twice is an error. */
#include <pthread.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef uint32_t UInt32; typedef int32_t OSStatus; typedef double Float64; typedef unsigned char Boolean;
typedef struct { UInt32 mSelector, mScope, mElement; } AudioObjectPropertyAddress;
typedef struct { Float64 mSampleRate; UInt32 mFormatID, mFormatFlags, mBytesPerPacket, mFramesPerPacket, mBytesPerFrame, mChannelsPerFrame, mBitsPerChannel, mReserved; } AudioStreamBasicDescription;
typedef struct AudioQueueBuffer {
    const UInt32 mAudioDataBytesCapacity; void *const mAudioData; UInt32 mAudioDataByteSize; void *mUserData;
    const UInt32 mPacketDescriptionCapacity; void *const mPacketDescriptions; UInt32 mPacketDescriptionCount;
} AudioQueueBuffer, *AudioQueueBufferRef;
typedef struct OpaqueAudioQueue *AudioQueueRef;
typedef void (*AudioQueueInputCallback)(void *, AudioQueueRef, AudioQueueBufferRef, const void *, UInt32, const void *);

/* where the fields lie, to be compared with the ctypes structures */
int fake_offsets(int *o) {
    int n = 0;
    o[n++] = sizeof(AudioObjectPropertyAddress); o[n++] = sizeof(AudioStreamBasicDescription);
    o[n++] = offsetof(AudioStreamBasicDescription, mFormatID); o[n++] = offsetof(AudioStreamBasicDescription, mBytesPerPacket);
    o[n++] = offsetof(AudioStreamBasicDescription, mFramesPerPacket); o[n++] = offsetof(AudioStreamBasicDescription, mBytesPerFrame);
    o[n++] = offsetof(AudioStreamBasicDescription, mChannelsPerFrame); o[n++] = offsetof(AudioStreamBasicDescription, mBitsPerChannel);
    o[n++] = offsetof(AudioQueueBuffer, mAudioDataBytesCapacity); o[n++] = offsetof(AudioQueueBuffer, mAudioData);
    o[n++] = offsetof(AudioQueueBuffer, mAudioDataByteSize); o[n++] = offsetof(AudioQueueBuffer, mUserData);
    return n;
}

#define CODE(a, b, c, d) ((UInt32)(a) << 24 | (UInt32)(b) << 16 | (UInt32)(c) << 8 | (UInt32)(d))
enum { BadObject = CODE('!', 'o', 'b', 'j'), Unknown = CODE('w', 'h', 'o', '?'), BadSize = CODE('!', 's', 'i', 'z') };

/* ---- Core Foundation: strings only, counted */
typedef struct { int kept; char text[]; } String;
int fake_strings;
void *CFStringCreateWithCString(void *a, const char *s, UInt32 encoding) {
    if (encoding != 0x08000100) return NULL;
    String *x = malloc(sizeof *x + strlen(s) + 1); x->kept = 1; strcpy(x->text, s); __sync_fetch_and_add(&fake_strings, 1); return x;
}
void CFRelease(void *s) { String *x = s; if (__sync_sub_and_fetch(&x->kept, 1) == 0) { __sync_fetch_and_sub(&fake_strings, 1); free(x); } }
long CFStringGetLength(void *s) { long n = 0; for (const char *p = ((String *)s)->text; *p; p++) n += (*p & 0xC0) != 0x80; return n; }      /* letters, not bytes */
Boolean CFStringGetCString(void *s, char *to, long room, UInt32 encoding) { String *x = s; if (encoding != 0x08000100 || (long)strlen(x->text) >= room) return 0; strcpy(to, x->text); return 1; }

/* ---- the devices */
typedef struct { UInt32 id; char uid[96], name[96]; int inputs, alive; int32_t hog; } Device;
static Device devices[32]; static int count; static UInt32 next_id = 40, default_input; static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
int fake_run_loop_was_set; int fake_rate = 16000; static int16_t sound[16000 * 60]; static int sound_length, sound_at;
static Device *by_id(UInt32 id) { for (int i = 0; i < count; i++) if (devices[i].id == id) return devices + i; return NULL; }
UInt32 fake_plug(const char *uid, const char *name, int inputs) {
    pthread_mutex_lock(&lock); Device *d = devices + count++; d->id = next_id++; d->inputs = inputs; d->alive = 1; d->hog = -1; snprintf(d->uid, 96, "%s", uid); snprintf(d->name, 96, "%s", name);
    UInt32 id = d->id; pthread_mutex_unlock(&lock); return id;
}
void fake_unplug(UInt32 id) { pthread_mutex_lock(&lock); Device *d = by_id(id); if (d) { *d = devices[--count]; if (default_input == id) default_input = 0; } pthread_mutex_unlock(&lock); }
void fake_default(UInt32 id) { default_input = id; }
void fake_hog(UInt32 id, int32_t pid) { by_id(id)->hog = pid; }
void fake_say(const int16_t *s, int n) { pthread_mutex_lock(&lock); memcpy(sound, s, n * 2); sound_length = n; sound_at = 0; pthread_mutex_unlock(&lock); }

static OSStatus property(UInt32 id, const AudioObjectPropertyAddress *a, UInt32 *size, void *out) {
    UInt32 need; const char *text = NULL; UInt32 number = 0; OSStatus r = 0;
    pthread_mutex_lock(&lock);
    if (id == 1 && a->mScope == CODE('g', 'l', 'o', 'b') && a->mSelector == CODE('d', 'e', 'v', '#')) {
        need = count * 4; if (out) { UInt32 room = *size / 4, n = 0; for (; n < room && n < (UInt32)count; n++) ((UInt32 *)out)[n] = devices[n].id; need = n * 4; }
        *size = need; goto done;
    }
    if (id == 1 && a->mSelector == CODE('d', 'I', 'n', ' ')) number = default_input;
    else {
        Device *d = by_id(id); if (!d) { r = BadObject; goto done; }
        if (a->mSelector == CODE('s', 't', 'm', '#') && a->mScope == CODE('i', 'n', 'p', 't')) { need = d->inputs * 4; if (out) { r = Unknown; goto done; } *size = need; goto done; }
        if (a->mScope != CODE('g', 'l', 'o', 'b')) { r = Unknown; goto done; }
        if (a->mSelector == CODE('u', 'i', 'd', ' ')) text = d->uid; else if (a->mSelector == CODE('l', 'n', 'a', 'm')) text = d->name;
        else if (a->mSelector == CODE('l', 'i', 'v', 'n')) number = d->alive; else if (a->mSelector == CODE('o', 'i', 'n', 'k')) number = d->hog; else { r = Unknown; goto done; }
    }
    need = text ? sizeof(void *) : 4;
    if (out) { if (*size != need) { r = BadSize; goto done; } if (text) *(void **)out = CFStringCreateWithCString(NULL, text, 0x08000100); else *(UInt32 *)out = number; }
    *size = need;
done:
    pthread_mutex_unlock(&lock); return r;
}
OSStatus AudioObjectGetPropertyDataSize(UInt32 id, const AudioObjectPropertyAddress *a, UInt32 qs, const void *q, UInt32 *size) { *size = 0; return property(id, a, size, NULL); }
OSStatus AudioObjectGetPropertyData(UInt32 id, const AudioObjectPropertyAddress *a, UInt32 qs, const void *q, UInt32 *size, void *out) { return property(id, a, size, out); }
OSStatus AudioObjectSetPropertyData(UInt32 id, const AudioObjectPropertyAddress *a, UInt32 qs, const void *q, UInt32 size, const void *in) {
    if (id != 1 || a->mSelector != CODE('r', 'n', 'l', 'p') || size != sizeof(void *)) return Unknown;
    fake_run_loop_was_set = *(void *const *)in == NULL; return 0;
}

/* ---- the queue */
struct OpaqueAudioQueue { AudioStreamBasicDescription as; AudioQueueInputCallback call; void *user; UInt32 device; AudioQueueBufferRef made[64], waiting[64]; int nmade, nwaiting; bool running, stop; pthread_t thread; pthread_mutex_t lock; };
int fake_queues, fake_not_yet, fake_silent;     /* queues that are open; how often to answer "cannot start yet"; a device that gives nothing */
OSStatus AudioQueueNewInput(const AudioStreamBasicDescription *f, AudioQueueInputCallback call, void *user, void *loop, void *mode, UInt32 flags, AudioQueueRef *out) {
    if (f->mFormatID != CODE('l', 'p', 'c', 'm') || f->mFormatFlags != 12 || f->mBytesPerFrame != 2 || f->mBytesPerPacket != 2 || f->mFramesPerPacket != 1 || f->mChannelsPerFrame != 1 || f->mBitsPerChannel != 16 || f->mReserved || flags) return CODE('f', 'm', 't', '?');
    AudioQueueRef q = calloc(1, sizeof *q); q->as = *f; q->call = call; q->user = user; pthread_mutex_init(&q->lock, NULL); __sync_fetch_and_add(&fake_queues, 1); *out = q; return 0;
}
OSStatus AudioQueueSetProperty(AudioQueueRef q, UInt32 id, const void *in, UInt32 size) {
    if (id != CODE('a', 'q', 'c', 'd')) return -66684;
    if (size != sizeof(void *)) return -66683;
    for (int i = 0; i < count; i++) if (!strcmp(devices[i].uid, (*(String *const *)in)->text)) { q->device = devices[i].id; return 0; }
    return -66680;
}
OSStatus AudioQueueAllocateBuffer(AudioQueueRef q, UInt32 bytes, AudioQueueBufferRef *out) {
    AudioQueueBuffer b = {.mAudioDataBytesCapacity = bytes, .mAudioData = malloc(bytes)}; AudioQueueBufferRef p = malloc(sizeof b); memcpy(p, &b, sizeof b); q->made[q->nmade++] = p; *out = p; return 0;
}
OSStatus AudioQueueEnqueueBuffer(AudioQueueRef q, AudioQueueBufferRef b, UInt32 n, const void *d) {
    OSStatus r = 0; pthread_mutex_lock(&q->lock);
    if (q->stop) r = -66632; else { for (int i = 0; i < q->nwaiting; i++) if (q->waiting[i] == b) r = -66666; if (!r) q->waiting[q->nwaiting++] = b; }
    pthread_mutex_unlock(&q->lock); return r;
}
static AudioQueueBufferRef take(AudioQueueRef q) { AudioQueueBufferRef b = NULL; pthread_mutex_lock(&q->lock); if (q->nwaiting) { b = q->waiting[0]; memmove(q->waiting, q->waiting + 1, --q->nwaiting * sizeof b); } pthread_mutex_unlock(&q->lock); return b; }
static void *run(void *arg) {
    AudioQueueRef q = arg; struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); char stamp[64] = {0};
    while (!q->stop) {
        AudioQueueBufferRef b = take(q); if (!b) { usleep(1000); continue; }
        int n = b->mAudioDataBytesCapacity / 2; t.tv_nsec += (long)(1e9 * n / q->as.mSampleRate); while (t.tv_nsec >= 1000000000) { t.tv_nsec -= 1000000000; t.tv_sec++; }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL);
        pthread_mutex_lock(&lock); bool there = by_id(q->device) != NULL && !fake_silent; int16_t *to = b->mAudioData;
        for (int i = 0; i < n; i++) to[i] = there && sound_at < sound_length ? sound[sound_at++] : 0;
        pthread_mutex_unlock(&lock);
        if (!there) { pthread_mutex_lock(&q->lock); if (!q->stop) q->waiting[q->nwaiting++] = b; pthread_mutex_unlock(&q->lock); continue; }     /* an unplugged device gives nothing more */
        b->mAudioDataByteSize = n * 2; q->call(q->user, q, b, stamp, n, NULL);
    }
    return NULL;
}
OSStatus AudioQueueStart(AudioQueueRef q, const void *when) { if (fake_not_yet > 0) { fake_not_yet--; return -66665; } if (!by_id(q->device)) return -66680; q->running = true; pthread_create(&q->thread, NULL, run, q); return 0; }
OSStatus AudioQueueStop(AudioQueueRef q, Boolean now) {
    pthread_mutex_lock(&q->lock); q->stop = true; pthread_mutex_unlock(&q->lock);
    if (q->running) { pthread_join(q->thread, NULL); q->running = false; }
    AudioQueueBufferRef b; while ((b = take(q))) { b->mAudioDataByteSize = 0; q->call(q->user, q, b, "", 0, NULL); }                             /* "Buffer callbacks are invoked during the stopping" */
    return 0;
}
OSStatus AudioQueueDispose(AudioQueueRef q, Boolean now) { if (q->running) AudioQueueStop(q, 1); for (int i = 0; i < q->nmade; i++) { free(q->made[i]->mAudioData); free(q->made[i]); } free(q); __sync_fetch_and_sub(&fake_queues, 1); return 0; }

/* ---- the three functions of libSystem that host/mac.py calls, with the parameters of pthread/qos.h, sys/sysctl.h and malloc/malloc.h */
unsigned fake_qos;
int fake_fast = 4;                      /* fast processors; 0: this Mac does not know the question */

int pthread_set_qos_class_self_np(unsigned qos, int relative) { fake_qos = qos; return relative ? 22 : 0; }

int sysctlbyname(const char *name, void *old, size_t *room, void *new_, size_t length) {
    if (strcmp(name, "hw.perflevel0.physicalcpu") || !fake_fast || *room != 4 || new_ || length) return -1;
    *(int *)old = fake_fast;
    return 0;
}

size_t fake_relieved;
size_t malloc_zone_pressure_relief(void *zone, size_t goal) { if (!zone && !goal) fake_relieved++; return 0; }
