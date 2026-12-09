/*
 * nw_wifi_* 弱定义桩。
 *
 * hakios_dada_wlan.c / hakios_dada_wifi.c 会引用 12 个 nw_wifi_* 符号，
 * 这些符号的真实实现在 tools/mk-ath12k.sh 生成的 ath12k 驱动里（需 REDWOOD_LX）。
 * 基线构建不接真驱动，先给弱定义让内核能链上；真驱动编进来后会覆盖。
 *
 * 数据符号的同名地址只保证存在，真实 layout 由引用方自己的声明决定。
 */

#define NW_WEAK __attribute__((weak))

typedef unsigned long nw_ulong_t;

NW_WEAK int nw_wifi_start(void *plat, void *board) { (void)plat; (void)board; return -1; }
NW_WEAK int nw_wifi_step(void) { return 0; }
NW_WEAK void nw_wifi_stop(void) { }
NW_WEAK int nw_wifi_scan(const void *ssid, nw_ulong_t len) { (void)ssid; (void)len; return -1; }
NW_WEAK int nw_wifi_connect(void *bss) { (void)bss; return -1; }
NW_WEAK int nw_wifi_disconnect(void) { return -1; }
NW_WEAK int nw_wifi_tx(const void *p, nw_ulong_t n) { (void)p; (void)n; return -1; }
NW_WEAK int nw_wifi_status_get(void *st) { (void)st; return -1; }
NW_WEAK int nw_wifi_bss_count(void) { return 0; }
NW_WEAK int nw_wifi_bss_get(int i, void *bss) { (void)i; (void)bss; return -1; }
NW_WEAK int nw_wifi_set_events(const void *ev) { (void)ev; return -1; }

NW_WEAK char nw_wifi_stats[256];
NW_WEAK unsigned long long nw_wifi_where[8];
