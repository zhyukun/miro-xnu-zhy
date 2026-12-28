// SPDX-License-Identifier: MIT
// Diagnostic log on UFS (boot argument miro-log=1): every two seconds the kernel message buffer and the board text the diagnostic
// page would show are written to the last 32 MiB of the root partition through NativeUfs's bounded log window, so a run can be read
// back afterwards with scripts/read-miro-log.py. The layout follows the sheng writer (UniXNU-sheng/package/BootLog.c), without the
// sheng-only export, diagnostic-file and autoreset sections.
//
// Window layout (4096-byte blocks): 0 header, 1..32 the kernel message buffer (oldest first), 33.. text slots of 16 blocks in a ring.
// The header is written last in each round, so a reader never trusts a slot the header does not count yet.
#include <stdarg.h>
#include <kern/thread.h>
#include <kern/clock.h>
#include <string.h>
#include <pexpert/pexpert.h>
#include <kern/misc_protos.h>
#include <IOKit/IOLib.h>

extern int native_ufs_log_open(uint64_t *, uint64_t *, const char **) __attribute__((weak_import));
extern int native_ufs_log_write(uint64_t, uint32_t, const void *) __attribute__((weak_import));
extern int native_ufs_log_sync(void) __attribute__((weak_import));
extern int native_ufs_log_probe(uint32_t, const char *) __attribute__((weak_import));
extern unsigned native_ufs_store_gpt_check(void) __attribute__((weak_import));
// The board diagnostic page is part of the optional boot-progress build. When it is absent these
// zero-filled fallbacks keep the writer linkable and simply log nothing for those rows.
__attribute__((weak)) char boot_progress_page_text[48][120];
__attribute__((weak)) char boot_progress_banner_text[49][120];
__attribute__((weak)) volatile unsigned boot_progress_banner_rows;
__attribute__((weak)) char boot_progress_panic_text[2048];
__attribute__((weak)) const char *boot_progress_tag(void) { return "miro"; }
extern unsigned long vm_kernel_slide;
extern char boot_process_rows[10][120];
extern void boot_process_snapshot(void);
extern void boot_process_capture(void);
extern volatile uint64_t native_data_persist_state __attribute__((weak_import));
extern volatile uint64_t native_data_persist_pages __attribute__((weak_import));
extern volatile uint64_t native_data_persist_loaded __attribute__((weak_import));
extern volatile uint64_t native_data_persist_writes __attribute__((weak_import));
extern volatile uint64_t native_data_persist_errors __attribute__((weak_import));
extern volatile uint64_t native_data_persist_first_lba __attribute__((weak_import));

// The kernel message buffer (bsd/sys/msgbuf.h); only these leading fields are read.
struct boot_log_msgbuf {int msg_magic, msg_size, msg_bufx, msg_bufr; char *msg_bufc;};
extern struct boot_log_msgbuf *msgbufp;

enum {MIRO_LOG_WINDOW_BLOCKS = 8192, LogBlock = 4096, LogMsgFirst = 1, LogMsgBlocks = 128, LogSlotFirst = 129, LogSlotBlocks = 16, LogPeriodMs = 2000, LogMaxErrors = 3};

struct boot_log_header {
  char magic[8];                 // "MIROLOG2"
  uint32_t version, header_bytes;
  uint64_t boot_id;              // CNTPCT when the writer started: tells one run from the next
  uint64_t first_lba;            // absolute 4096-byte LBA of block 0 on LUN 0
  uint32_t window_blocks, msg_first, msg_blocks, msg_bytes, slot_first, slot_blocks, slot_count, slots_written;
  uint32_t uptime_s, rounds, write_errors, gpt_open, gpt_last, state;
  char tag[32];
};

volatile uint32_t boot_log_state, boot_log_rounds, boot_log_errors;
volatile uint64_t boot_log_first_lba;
static int boot_log_started;
static uint8_t boot_log_buffer[LogMsgBlocks * LogBlock] __attribute__((aligned(LogBlock)));

static uint64_t log_ticks(void)
{
  uint64_t value;
  __asm__ volatile("mrs %0, cntpct_el0" : "=r"(value));
  return value;
}

// Copy the kernel message buffer into out (LogMsgBlocks * LogBlock bytes), oldest line first, and return the bytes used.
static uint32_t copy_msgbuf(void *out)
{
  struct boot_log_msgbuf *m = msgbufp;
  if (!m || !m->msg_bufc || m->msg_size <= 0 || !m->msg_bufx) return 0;
  char *dst = (char *)out;
  const uint32_t limit = LogMsgBlocks * LogBlock;
  uint32_t size = (uint32_t)m->msg_size, used = 0;
  if (size > limit) size = limit;
  uint32_t at = (uint32_t)m->msg_bufr % size;
  for (uint32_t i = 0; i < size; ++i) {
    dst[used] = m->msg_bufc[at];
    ++used;
    if (++at >= size) at = 0;
    if (used >= limit) break;
  }
  return used;
}

// Render the board text: diagnostic page rows, live banner, caught panic text and the Data store counters.
static void compose(char *out, unsigned bytes, unsigned round, unsigned now)
{
  memset(out, 0, bytes);
  unsigned at = 0;
  {
    for (unsigned row = 0; row < 48 && at + 121 <= bytes; ++row) {
      memcpy(out + at, boot_progress_page_text[row], 120);
      at += 121;
    }
  }
  unsigned banner = boot_progress_banner_rows;
  for (unsigned i = 0; i < banner && i < 49 && at + 121 <= bytes; ++i) {
    memcpy(out + at, boot_progress_banner_text[i], 120);
    at += 121;
  }
  if (&boot_process_capture) boot_process_capture();
  if (&boot_process_snapshot) boot_process_snapshot();
  for (unsigned i = 0; i < 10 && at + 121 <= bytes; ++i) {
    memcpy(out + at, boot_process_rows[i], 120);
    at += 121;
  }
  char line[160];
  unsigned n = 0;
  for (unsigned i = 0; i < sizeof boot_progress_panic_text && boot_progress_panic_text[i] && n < sizeof line - 1; ++i) {
    line[n++] = boot_progress_panic_text[i];
  }
  line[n] = 0;
  if (n && at + 161 <= bytes) {
    memcpy(out + at, line, 160);
    at += 161;
  }
  snprintf(line, sizeof line, "miro-log round %u t=%us slide=0x%lx", round, now, vm_kernel_slide);
  if (at + 161 <= bytes) { memcpy(out + at, line, 160); at += 161; }
  snprintf(line, sizeof line, "Data store state=%llu pages=%llu loaded=%llu writes=%llu errors=%llu first=%llu",
      &native_data_persist_state ? native_data_persist_state : 0,
      &native_data_persist_pages ? native_data_persist_pages : 0,
      &native_data_persist_loaded ? native_data_persist_loaded : 0,
      &native_data_persist_writes ? native_data_persist_writes : 0,
      &native_data_persist_errors ? native_data_persist_errors : 0,
      &native_data_persist_first_lba ? native_data_persist_first_lba : 0);
  if (at + 161 <= bytes) { memcpy(out + at, line, 160); at += 161; }
}

static void boot_log_writer_impl(int in_thread);
static void boot_log_writer(void *arg, wait_result_t) { boot_log_writer_impl(arg != 0); }
static void boot_log_writer_impl(int in_thread)
{
  uint64_t first = 0, blocks = 0;
  const char *why = 0;
  if (!&native_ufs_log_open || !&native_ufs_log_write || !&native_ufs_log_sync) {
    boot_log_state = 1;
    return;
  }
  if (!native_ufs_log_open(&first, &blocks, &why) || !blocks) {
    /* bsd_init already opened the window earlier; reuse it instead of refusing to write. */
    if (why && strcmp(why, "already open") == 0) {
      blocks = MIRO_LOG_WINDOW_BLOCKS;
      if (&native_ufs_log_probe) native_ufs_log_probe(0xE5, "reusing open window");
    } else {
      boot_log_state = 1;
      if (&native_ufs_log_probe) native_ufs_log_probe(0xE3, why ? why : "open refused");
      return;
    }
  } else if (&native_ufs_log_probe) {
    native_ufs_log_probe(0xE4, "window open");
  }
  boot_log_first_lba = first;
  const uint32_t slot_count = (uint32_t)((blocks - LogSlotFirst) / LogSlotBlocks);
  struct boot_log_header h;
  memset(&h, 0, sizeof h);
  memcpy(h.magic, "MIROLOG2", 8);
  h.version = 1; h.header_bytes = sizeof h;
  h.boot_id = log_ticks(); h.first_lba = first; h.window_blocks = (uint32_t)blocks;
  h.msg_first = LogMsgFirst; h.msg_blocks = LogMsgBlocks;
  h.slot_first = LogSlotFirst; h.slot_blocks = LogSlotBlocks; h.slot_count = slot_count;
  h.gpt_open = h.gpt_last = &native_ufs_store_gpt_check ? native_ufs_store_gpt_check() : 0xff;
  strlcpy(h.tag, boot_progress_tag(), sizeof h.tag);
  uint64_t f = 0;
  __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(f));
  if (!f) f = 19200000;
  const uint64_t start = log_ticks();
  uint32_t errors = 0;
  boot_log_state = 2;
  int first_round = !in_thread;
  for (;;) {
    const unsigned now = (unsigned)((log_ticks() - start) / f);
    int ok = 1;
    memset(boot_log_buffer, 0, LogSlotBlocks * LogBlock);
    compose((char *)boot_log_buffer, LogSlotBlocks * LogBlock, h.slots_written, now);
    ok &= native_ufs_log_write(LogSlotFirst + (uint64_t)(h.slots_written % slot_count) * LogSlotBlocks, LogSlotBlocks, boot_log_buffer);
    memset(boot_log_buffer, 0, LogMsgBlocks * LogBlock);
    h.msg_bytes = copy_msgbuf(boot_log_buffer);
    ok &= native_ufs_log_write(LogMsgFirst, LogMsgBlocks, boot_log_buffer);
    if (ok) ++h.slots_written;
    else ++h.write_errors;
    h.uptime_s = now; h.rounds = ++boot_log_rounds; h.state = boot_log_state;
    if (&native_ufs_store_gpt_check && !(h.rounds % 30)) h.gpt_last = native_ufs_store_gpt_check();
    memset(boot_log_buffer, 0, LogBlock);
    memcpy(boot_log_buffer, &h, sizeof h);
    ok &= native_ufs_log_write(0, 1, boot_log_buffer);
    ok &= native_ufs_log_sync();
    if (!ok) {boot_log_errors = ++errors;} else errors = 0;
    if (errors >= LogMaxErrors) {boot_log_state = 3; return;}
    if (h.gpt_last != h.gpt_open) {boot_log_state = 4; return;}
    /* The touch probe (kits/miro/MiroTouchProbe.c) runs once, from this thread, and only when
     * the boot argument touch=<n> is present. It is a weak import on purpose: a kernel built
     * without the touch archive links and logs exactly as before. */
    if (in_thread) {
      /* miro：printf.c 的 miro_log_tick 负责两件事——把内核环写进 oops 分区（l23，
       * 不加密、Android 侧无需 root 即可读），以及 miro-autoreset 的计时返回
       * bootloader（l30）。它一直没有调用者，等于这两条通道都是死代码；writer
       * 线程是唯一一直在跑的循环，就在这里驱动它。节流在 miro_log_tick 内部。 */
      extern void miro_log_tick(void) __attribute__((weak_import));
      if (&miro_log_tick) miro_log_tick();
      static int touch_probe_done;
      extern void miro_touch_probe(void) __attribute__((weak_import));
      if (!touch_probe_done && &miro_touch_probe) {
        touch_probe_done = 1;
        miro_touch_probe();
      }
      /* The display probe (kits/miro/MiroDisplayProbe.c) is the same contract: weak import, one
       * call, and only when miro-display=<n> is on the boot command line. */
      static int display_probe_done;
      extern void miro_display_probe(void) __attribute__((weak_import));
      if (!display_probe_done && &miro_display_probe) {
        display_probe_done = 1;
        miro_display_probe();
      }
      /* Read-only peripheral probes (buttons=<n>, tsens=<n>): same weak one-shot contract. */
      static int buttons_probe_done;
      extern void miro_buttons_probe(void) __attribute__((weak_import));
      if (!buttons_probe_done && &miro_buttons_probe) {
        buttons_probe_done = 1;
        miro_buttons_probe();
      }
      static int tsens_probe_done;
      extern void miro_tsens_probe(void) __attribute__((weak_import));
      if (!tsens_probe_done && &miro_tsens_probe) {
        tsens_probe_done = 1;
        miro_tsens_probe();
      }
    }
    if (first_round) {
      /* The bootstrap caller keeps this round and hands the loop to one writer thread. */
      first_round = 0;
      thread_t thread;
      if (kernel_thread_start_priority(boot_log_writer, (void *)1, MINPRI_KERNEL, &thread) != KERN_SUCCESS) {
        boot_log_state = 5;
        return;
      }
      thread_deallocate(thread);
      return;
    }
    IOSleep(LogPeriodMs);
  }
}

// Start the writer the first time it is called with miro-log=1.
void boot_log_start(void)
{
  if (boot_log_started) return;
  boot_log_started = 1;
  uint32_t mode = 0;
  if (!PE_parse_boot_argn("miro-log", &mode, sizeof mode) || mode != 1) {
    if (&native_ufs_log_probe) native_ufs_log_probe(0xE0, "miro-log off");
    return;
  }
  if (!&native_ufs_log_open || !&native_ufs_log_write || !&native_ufs_log_sync) {
    if (&native_ufs_log_probe) native_ufs_log_probe(0xE1, "weak import missing");
    return;
  }
  if (&native_ufs_log_probe) native_ufs_log_probe(0xE2, "writer entering");
  boot_log_writer_impl(0);
}/* ===== miro 屏幕文本控制台 ============================================
 * arm_vm_init 在用 ml_io_map 拿到帧缓冲的内核 VA 之后调用 miro_fb_init()；
 * 此后 printf.c 里的 miro_printbuf_putc 会把每个 kprintf 字符转进 miro_fb_putc，
 * 内核的输出就直接出现在屏幕上（字模复用 package/Font.h，和 BootProgress 同一套）。
 */
#include <stdint.h>
#include "Font.h"
#define MIRO_FB_CELL_W 6
#define MIRO_FB_CELL_H 14
static const uint64_t miro_fb_font[] = GLYPH_FONT;
static uintptr_t miro_fb_frame;
static unsigned miro_fb_width, miro_fb_height, miro_fb_stride, miro_fb_scale = 1;
static unsigned miro_fb_cols, miro_fb_row = 10, miro_fb_col;
static int miro_fb_graphics;   /* IOMobileFramebuffer took over; keep logging to the ring, stop drawing */

void miro_fb_graphics_on(void);
void miro_fb_kernel_info(uintptr_t *frame, unsigned *width, unsigned *height, unsigned *stride);

static void
miro_fb_glyph(unsigned row, unsigned col, unsigned code)
{
  if (code < 32 || code > 126) code = '?';
  uint64_t glyph = miro_fb_font[code - 32];
  unsigned scale = miro_fb_scale;
  unsigned y0 = row * MIRO_FB_CELL_H * scale;
  unsigned x0 = col * MIRO_FB_CELL_W * scale;
  if (y0 + MIRO_FB_CELL_H * scale > miro_fb_height ||
      x0 + MIRO_FB_CELL_W * scale > miro_fb_width) return;
  for (unsigned y = 0; y < MIRO_FB_CELL_H; ++y) {
    unsigned bits = y < 6 ? (unsigned)(glyph >> (32 + y * 5))
                   : y < 12 ? (unsigned)(glyph >> ((y - 6) * 5)) : 0;
    for (unsigned dx = 0; dx < MIRO_FB_CELL_W; ++dx) {
      uint32_t color = (dx < 5 && ((bits >> dx) & 1)) ? 0x00FFFFFFu : 0x00000000u;
      for (unsigned sy = 0; sy < scale; ++sy) {
        for (unsigned sx = 0; sx < scale; ++sx) {
          uintptr_t at = miro_fb_frame + (uintptr_t)(y0 + y * scale + sy) * miro_fb_stride +
                         (uintptr_t)(x0 + dx * scale + sx) * 4;
          *(volatile uint32_t *)at = color;
        }
      }
    }
  }
}

void
miro_fb_init(uintptr_t frame, unsigned width, unsigned height, unsigned stride, unsigned depth)
{
  if (miro_fb_frame || !frame || !width || !height || !stride || depth != 32) return;
  if (stride < width * 4u) return;
  miro_fb_frame = frame;
  miro_fb_width = width;
  miro_fb_height = height;
  miro_fb_stride = stride;
  miro_fb_scale = (width >= 2160 && height >= 1400) ? 3 : (width >= 1080 ? 2 : 1);
  miro_fb_cols = width / (MIRO_FB_CELL_W * miro_fb_scale);
  if (miro_fb_cols > 118) miro_fb_cols = 118;
  miro_fb_row = 10;
  miro_fb_col = 0;
  /* 文本区清黑，顺便擦掉装载器留下的菜单字 */
  for (unsigned y = MIRO_FB_CELL_H * miro_fb_scale * 10; y < height; ++y)
    for (unsigned x = 0; x < width; ++x)
      *(volatile uint32_t *)(miro_fb_frame + (uintptr_t)y * stride + (uintptr_t)x * 4) = 0;
  __asm__ volatile("dsb sy" ::: "memory");
}

static unsigned
miro_fb_last_row(void)
{
  unsigned cell = MIRO_FB_CELL_H * miro_fb_scale;
  unsigned rows = miro_fb_height / cell;
  return rows ? rows - 1 : 0;
}

/* 满屏后把第 10 行以下的文字整体上移一行，否则 -v 的几百行滚完就再没有输出，
 * [legacy] 那 20 条永远看不到。整块搬 17 MB，CPU 拷贝在 20-40 ms 量级。 */
static void
miro_fb_shift(void)
{
  unsigned top = MIRO_FB_CELL_H * miro_fb_scale * 10;
  unsigned cell = MIRO_FB_CELL_H * miro_fb_scale;
  unsigned body;
  if (miro_fb_height < top + cell * 2) return;
  body = miro_fb_height - top - cell;
  uint64_t *dst = (uint64_t *)(miro_fb_frame + (uintptr_t)top * miro_fb_stride);
  uint64_t *src = (uint64_t *)(miro_fb_frame + (uintptr_t)(top + cell) * miro_fb_stride);
  size_t words = (size_t)body * miro_fb_stride / sizeof(uint64_t);
  for (size_t i = 0; i < words; ++i) dst[i] = src[i];
  for (unsigned y = body; y < body + cell; ++y) {
    volatile uint32_t *px = (volatile uint32_t *)(miro_fb_frame + (uintptr_t)(top + y) * miro_fb_stride);
    for (unsigned x = 0; x < miro_fb_width; ++x) px[x] = 0;
  }
  __asm__ volatile("dsb sy" ::: "memory");
}

static void
miro_fb_clamp(void)
{
  if (miro_fb_row > miro_fb_last_row()) {
    miro_fb_shift();
    miro_fb_row = miro_fb_last_row();
  }
}

/* ---- panic 前的整屏重画 ----
 * 屏幕是这台机器唯一的输出通道。panic 之前把最近若干行重画一遍，这样即使
 * 已经被后面的输出滚走、或者 panic 发生在没人再刷屏的地方，最后那段诊断
 * 仍然留在屏幕上。缓冲是固定大小，写满就覆盖最旧的一行。 */
#define MIRO_RING_LINES 40
#define MIRO_RING_COLS 96
static char miro_ring[MIRO_RING_LINES][MIRO_RING_COLS];
static uint16_t miro_ring_len[MIRO_RING_LINES];
static unsigned miro_ring_head;    /* 下一个写入位置 */
static unsigned miro_ring_count;
static char miro_cur[MIRO_RING_COLS];
static unsigned miro_cur_len;

static void
miro_ring_newline(void)
{
  if (!miro_cur_len) return;
  unsigned at = miro_ring_head;
  unsigned n = miro_cur_len < MIRO_RING_COLS ? miro_cur_len : MIRO_RING_COLS;
  for (unsigned i = 0; i < n; ++i) miro_ring[at][i] = miro_cur[i];
  miro_ring_len[at] = (uint16_t)n;
  miro_ring_head = (at + 1) % MIRO_RING_LINES;
  if (miro_ring_count < MIRO_RING_LINES) miro_ring_count++;
  miro_cur_len = 0;
}

void
miro_fb_replay(void)
{
  /* 最后一行可能还没换行：先把它提交进环，否则 panic 打的那半行会丢。 */
  if (miro_cur_len) miro_ring_newline();
  if (!miro_fb_frame || !miro_ring_count) return;
  /* 帧缓冲映射是 device 内存（WC/NC，不是 cacheable）。逐字写 1440x3200
   * 就是 460 万次总线事务，panic 场景里会卡几百毫秒到几秒。用 16 字节
   * stp 一次写 4 个像素，事务数降到 1/4。stride 不保证 16 对齐，尾部
   * 收尾逐字清。 */
  {
    uintptr_t begin = (uintptr_t)miro_fb_frame;
    uintptr_t end = begin + (uintptr_t)miro_fb_height * (uintptr_t)miro_fb_stride;
    uintptr_t wide_end = end & ~(uintptr_t)15;
    uintptr_t p = begin;
    if (p < wide_end) {
      __asm__ volatile(
        "1:\n\t"
        "stp xzr, xzr, [%0], #16\n\t"
        "cmp %0, %1\n\t"
        "b.lo 1b\n\t"
        : "+r"(p)
        : "r"(wide_end)
        : "memory", "cc");
    }
    for (; p < end; p += 4) *(volatile uint32_t *)p = 0;
  }
  miro_fb_row = 0;
  miro_fb_col = 0;
  unsigned first = (miro_ring_head + MIRO_RING_LINES - miro_ring_count) % MIRO_RING_LINES;
  for (unsigned i = 0; i < miro_ring_count; ++i) {
    unsigned at = (first + i) % MIRO_RING_LINES;
    for (unsigned k = 0; k < miro_ring_len[at]; ++k) {
      if (miro_fb_col >= miro_fb_cols) { miro_fb_col = 0; miro_fb_row++; }
      if (miro_fb_row > miro_fb_last_row()) miro_fb_row = miro_fb_last_row();
      miro_fb_glyph(miro_fb_row, miro_fb_col, (unsigned char)miro_ring[at][k]);
      miro_fb_col++;
    }
    miro_fb_col = 0;
    miro_fb_row++;
  }
  __asm__ volatile("dsb sy" ::: "memory");
}

static void
miro_fb_putc_raw(char c)
{
  if (!miro_fb_frame) return;
  if (c == '\r') { miro_fb_col = 0; return; }
  if (c == '\n') { miro_ring_newline(); miro_fb_col = 0; miro_fb_row++; miro_fb_clamp(); return; }
  if (c == '\t') c = ' ';
  if (c < 32 || c > 126) return;
  if (miro_cur_len < MIRO_RING_COLS) miro_cur[miro_cur_len++] = c;
  if (miro_fb_col >= miro_fb_cols) { miro_fb_col = 0; miro_fb_row++; }
  miro_fb_clamp();
  miro_fb_glyph(miro_fb_row, miro_fb_col, (unsigned char)c);
  miro_fb_col++;
}

/* 显示服务接管后停止文本绘制（防止日志覆盖桌面帧），但仍把最近日志收进环，
 * panic 时 miro_fb_replay()/miro_fb_putc_raw() 仍能把整屏诊断重画出来。 */
void
miro_fb_graphics_on(void)
{
  miro_fb_graphics = 1;
}

/* 导出 arm_vm_init 已经 ml_io_map 好的帧缓冲 VA/几何，供 IOMobileFramebuffer 复用，
 * 不再做第三次 ml_io_map。 */
void
miro_fb_kernel_info(uintptr_t *frame, unsigned *width, unsigned *height, unsigned *stride)
{
  if (frame) *frame = miro_fb_frame;
  if (width) *width = miro_fb_width;
  if (height) *height = miro_fb_height;
  if (stride) *stride = miro_fb_stride;
}

void
miro_fb_putc(char c)
{
  if (!miro_fb_frame) return;
  if (!miro_fb_graphics) {
    miro_fb_putc_raw(c);
    return;
  }
  if (c == '\r') { miro_fb_col = 0; return; }
  if (c == '\n') { miro_ring_newline(); miro_fb_col = 0; return; }
  if (c == '\t') c = ' ';
  if (c < 32 || c > 126) return;
  if (miro_cur_len < MIRO_RING_COLS) miro_cur[miro_cur_len++] = c;
}

/* ===== panic 正文预打印 ==================================================
 * panic_trap_to_debugger 在陷入调试器之前调用这里。TRAP_DEBUGGER 是一条 Apple
 * 私有编码（0xe7ffdeff），通用 ARMv8 上被判未定义指令，XNU 自己的 panic 正文
 * （在 handle_debugger_trap 里打印）因此永远出不来 —— 屏幕是唯一输出通道。
 * 这里在陷入前把消息补上：
 *   1) 逐字符直写格式串原文，不经过 console/msgbuf，零风险；
 *   2) __doprnt 展开一份完整消息，输出也只接帧缓冲。
 * 不能用 vprintf：它最后会走 console_printbuf_clear -> PE_kputc，而早期 panic
 * 时 PE_kputc 还是 NULL（QEMU 上已复现：打印完文字后跳 0 的 Prefetch Abort）。
 * 只做一次，避免嵌套 panic 反复刷屏。
 */
extern int __doprnt(const char *fmt, va_list argp,
    void (*putc)(int, void *arg), void *arg, int radix, int is_log);
static volatile unsigned miro_panic_pre_used;

/* ===== panic 调用者转储（文字，不依赖屏幕几何） ========================
 * panic_trap_to_debugger 在陷入调试器前栈帧仍然完整，沿 FP 链能走到真正
 * 调用 panic() 的那一行。这里只解引用明确落在内核线性映射区
 * [0xfffffff000000000, 0xfffffff010000000)、8 字节对齐、且单调递增的帧，
 * 避免 panic 过程中再触发 Data Abort 把屏幕变成别的点阵。
 */
static void
miro_panic_puts(const char *s)
{
  while (*s) miro_fb_putc_raw(*s++);
}

static void
miro_panic_hex(uint64_t v)
{
  static const char hexd[] = "0123456789abcdef";
  char b[19];
  int i;
  b[0] = '0'; b[1] = 'x';
  for (i = 0; i < 16; ++i) b[2 + i] = hexd[(v >> ((15 - i) * 4)) & 0xf];
  b[18] = 0;
  for (i = 0; i < 18; ++i) miro_fb_putc_raw(b[i]);
}

static int
miro_panic_fp_ok(uint64_t fp)
{
  return (fp & 7) == 0 && fp >= 0xfffffff000000000ULL && fp < 0xfffffff010000000ULL;
}

static void
miro_panic_dump_frames(const char *fmt)
{
  uint64_t lr = (uint64_t)__builtin_return_address(0);
  uint64_t fp = (uint64_t)__builtin_frame_address(0);
  uint64_t next, ra;
  int n;
  char d;

  miro_fb_putc_raw('\n');
  miro_panic_puts("PANIC FMT="); miro_panic_hex((uint64_t)(uintptr_t)fmt);
  miro_panic_puts(" LR="); miro_panic_hex(lr);
  miro_panic_puts(" FP="); miro_panic_hex(fp);
  miro_fb_putc_raw('\n');

  for (n = 0; n < 8 && miro_panic_fp_ok(fp); ++n) {
    ra = *(volatile uint64_t *)(fp + 8);
    d = (char)('0' + n);
    miro_panic_puts("F");
    miro_fb_putc_raw(d);
    miro_panic_puts(" FP="); miro_panic_hex(fp);
    miro_panic_puts(" RA="); miro_panic_hex(ra);
    miro_fb_putc_raw('\n');
    next = *(volatile uint64_t *)fp;
    if (!miro_panic_fp_ok(next) || next <= fp) break;
    fp = next;
  }
}


static void
miro_panic_fb_putc(int ch, void *arg)
{
  (void)arg;
  miro_fb_putc_raw((char)ch);
}

void
miro_panic_preprint(const char *fmt, va_list *args)
{
  const char *tag = "*** MIRO PANIC: ";
  unsigned i;

  if (!miro_fb_frame || !fmt) return;
  if (__atomic_exchange_n(&miro_panic_pre_used, 1, __ATOMIC_ACQ_REL)) return;

  miro_fb_putc_raw('\n');
  for (i = 0; tag[i]; ++i) miro_fb_putc_raw(tag[i]);
  for (i = 0; fmt[i] && i < 300; ++i) miro_fb_putc_raw(fmt[i]);
  miro_fb_putc_raw('\n');

  if (args) {
    va_list copy;
    va_copy(copy, *args);
    __doprnt(fmt, copy, miro_panic_fb_putc, NULL, 16, 1);
    va_end(copy);
    miro_fb_putc_raw('\n');
  }
  miro_panic_dump_frames(fmt);
  __asm__ volatile("dsb sy" ::: "memory");
}

/* ===== kprintf 桥接 =====================================================
 * kprintf（pexpert/arm/pe_kprintf.c）走 _doprnt_log -> PE_kputc，完全绕过
 * printf.c 的 miro_printbuf_putc —— 所以内核自己的 kprintf 日志一条都不上屏。
 * 真机上刷出来的只有板级包里的 printf（QUSB PROBE 那几行就是这么来的），
 * 而 "kprintf initialized"、panic 前后的各种内核日志全部消失。
 * PE_init_kprintf 已经给 PE_kputc 赋了 serial/console 回调，这里在它外面包
 * 一层：先画帧缓冲，再交给原来的出口（串口日志照旧）。
 */
extern void (*PE_kputc)(char c);
static void (*miro_kputc_prev)(char);

static void
miro_kputc_bridge(char c)
{
  miro_fb_putc(c);
  if (miro_kputc_prev) miro_kputc_prev(c);
}

void
miro_kprintf_redirect(void)
{
  if (!PE_kputc || PE_kputc == miro_kputc_bridge) return;
  miro_kputc_prev = PE_kputc;
  PE_kputc = miro_kputc_bridge;
}
