#!/usr/bin/env python3
"""Test the repurposed2gvap blob, the private apply and the security conversion of the feature.

Run from any directory: python3 tests/repurposed_cloud/test_repurposed_2g_vap.py

The production functions are extracted unchanged and compiled with the vendored cJSON:
- decode_repurposed_vap_object() (wifi_decoder.c), the Repurposed2GVap object,
- private_home_exec_common_handler() (wifi_multidoc_webconfig.c), the cloud privatessid blob
  handler, which does not read the feature (XPC sends it in its own subdoc),
- wifi_repurposed_vap_exec_handler() (wifi_multidoc_webconfig.c), the cloud repurposed2gvap blob
  handler, with the blob agreed with the cloud ({"Version", "SubDocName", "Repurposed2GVap"}) and
  the keys webcfg appends; it answers once the request is applied,
- webconfig_hal_private_vap_apply() (wifi_ctrl_webconfig.c), the private subdoc apply,
- the security conversion of the private vaps while the feature is enabled (wifi_ctrl_webconfig.c):
  the table of the PRD, and the configured security kept for wifidb.
The private vap blob parsing, the HAL, the apply of a request and the queue are counted stubs. The
repurposed2gvap subdoc's registration (sub_docs[]) and bus element are checked in the sources.
"""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def extract(path, name):
    source = (ROOT / path).read_text()
    match = re.search(r'^(?:static )?[\w* ]+\b' + name + r'\([^;]+?\n\{.*?^\}', source, re.M | re.S)
    if not match:
        raise AssertionError(f'{name}: source function missing in {path}')
    return match.group()


def security_mode_type():
    header = (ROOT / 'source/core/wifi_ctrl.h').read_text()
    match = re.search(r'^typedef struct \{\n    wifi_security_modes_t mode;.*?\} repurposed_vap_security_mode_t;',
                      header, re.M | re.S)
    if not match:
        raise AssertionError('repurposed_vap_security_mode_t missing in source/core/wifi_ctrl.h')
    return match.group()


def header_definitions():
    header = (ROOT / 'include/wifi_webconfig.h').read_text()
    define = re.search(r'^#define WIFI_REPURPOSED_VAP_OBJECT .*$', header, re.M)
    subdoc = re.search(r'^#define WIFI_REPURPOSED_VAP_SUBDOC .*$', header, re.M)
    enum = re.search(r'^typedef enum \{\n    webconfig_repurposed_vap_unchanged.*?\} webconfig_repurposed_vap_t;',
                     header, re.M | re.S)
    if not define or not subdoc or not enum:
        raise AssertionError('Repurposed2GVap definitions missing in include/wifi_webconfig.h')
    return define.group() + '\n' + subdoc.group() + '\n' + enum.group() + '\n'


PREAMBLE = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#define RETURN_OK 0
#define RETURN_ERR -1
#define UINT unsigned int
#define MAX_VAP 8
#define MAX_NUM_RADIOS 3
#define BOOL bool
#define MAX_REPURPOSED_VAP_BLOB_APPLY_TIMEOUT 80
#define WIFI_CTRL 0
#define WIFI_WEBCONFIG 1
#define WIFI_MGR 2
#define VALIDATION_FALIED 1
#define WIFI_HAL_FAILURE 2
#define wifi_util_error_print(module, ...) ((void)(module), fprintf(stderr, __VA_ARGS__))
#define wifi_util_info_print(module, ...) ((void)(module), fprintf(stderr, __VA_ARGS__))
#define wifi_util_repurposed_error(module, ...) ((void)(module), fprintf(stderr, "SREESH: " __VA_ARGS__))
#define wifi_util_repurposed_info(module, ...) ((void)(module), fprintf(stderr, "SREESH: " __VA_ARGS__))
typedef enum { webconfig_error_none = 0, webconfig_error_decode = 2, webconfig_error_not_permitted = 9 } webconfig_error_t;
typedef enum { webconfig_subdoc_type_private = 0, webconfig_subdoc_type_home = 1 } webconfig_subdoc_type_t;
'''

TYPES = r'''
typedef enum { wifi_security_mode_none = 1, wifi_security_mode_wpa2_personal = 4,
    wifi_security_mode_wpa3_personal = 16, wifi_security_mode_wpa3_transition = 32,
    wifi_security_mode_wpa3_compatibility = 64 } wifi_security_modes_t;
typedef enum { wifi_encryption_none = 0, wifi_encryption_aes = 2,
    wifi_encryption_aes_gcmp256 = 4 } wifi_encryption_method_t;
typedef enum { wifi_mfp_cfg_disabled, wifi_mfp_cfg_optional, wifi_mfp_cfg_required } wifi_mfp_cfg_t;
typedef enum { wifi_security_key_type_psk = 0, wifi_security_key_type_sae = 2,
    wifi_security_key_type_psk_sae = 3 } wifi_security_key_type_t;
typedef struct {
    wifi_security_modes_t mode;
    wifi_encryption_method_t encr;
    wifi_mfp_cfg_t mfp;
    BOOL wpa3_transition_disable;
    int rekey_interval;
    union { struct { wifi_security_key_type_t type; char key[64]; } key; } u;
} wifi_vap_security_t;
''' + security_mode_type() + r'''
typedef struct { unsigned char opaque[64]; } wifi_vap_info_t;
typedef struct { int numRadios; } wifi_platform_property_t;
typedef struct { wifi_platform_property_t wifi_prop; } wifi_hal_capability_t;
typedef struct { int unused; } rdk_wifi_radio_t;
typedef struct { wifi_hal_capability_t hal_cap; rdk_wifi_radio_t radios[MAX_NUM_RADIOS];
    webconfig_repurposed_vap_t repurposed_vap; bool repurposed_vap_wpa2; } webconfig_subdoc_decoded_data_t;
typedef struct { struct { webconfig_subdoc_decoded_data_t decoded; } u; } webconfig_subdoc_data_t;
typedef struct { int ErrorCode; char ErrorMsg[128]; } Err, *pErr;
typedef struct { bool repurposed_security_converted;
    repurposed_vap_security_mode_t repurposed_security_original[MAX_VAP];
    bool repurposed_request_pending; bool repurposed_request_enable; } wifi_ctrl_t;
typedef struct { int unused; } wifi_hal_cap_t;
typedef struct { wifi_hal_cap_t hal_cap; } wifi_mgr_t;
typedef struct { bool repurposed_vap_enable; } wifi_rfc_dml_parameters_t;
typedef enum { WIFI_FREQUENCY_2_4_BAND = 1, WIFI_FREQUENCY_5_BAND = 2, WIFI_FREQUENCY_6_BAND = 16 } wifi_freq_bands_t;
typedef struct { wifi_freq_bands_t band; } wifi_radio_operationParam_t;

/* cloud handler stubs */
static int blob_parse_ret, derive_ret, push_ret;
static int derive_calls, push_calls, blob_parse_calls;
static webconfig_repurposed_vap_t pushed_request;
static pErr create_execRetVal(void) { pErr e = calloc(1, sizeof(Err)); return e; }
static void webconfig_init_subdoc_data(webconfig_subdoc_data_t *data) { memset(data, 0, sizeof(*data)); }
static int update_vap_info_with_blob_info(void *blob, void *amenities, webconfig_subdoc_data_t *data,
    const char *prefix, bool managed, pErr ret)
{ (void)blob; (void)amenities; (void)data; (void)prefix; (void)managed; (void)ret; blob_parse_calls++; return blob_parse_ret; }
static webconfig_error_t derive_repurposed_vap_config(wifi_platform_property_t *prop, rdk_wifi_radio_t *radios,
    bool wpa2, wifi_vap_info_t *vap)
{ (void)prop; (void)radios; (void)wpa2; memset(vap, 0, sizeof(*vap)); derive_calls++; return (webconfig_error_t)derive_ret; }
static int push_blob_data(webconfig_subdoc_data_t *data, webconfig_subdoc_type_t type)
{ (void)type; push_calls++; pushed_request = data->u.decoded.repurposed_vap; return push_ret; }

/* repurposed2gvap handler stubs: the request applied by the control thread */
static int target_index = 8, apply_ret, apply_calls;
static bool applied_enable;
static unsigned int applied_timeout;
static int getRepurposeTargetVapIndex(void) { return target_index; }
static int apply_repurposed_vap_request(bool enable, unsigned int timeout_sec)
{ apply_calls++; applied_enable = enable; applied_timeout = timeout_sec; return apply_ret; }

/* private apply stubs */
static wifi_mgr_t mgr;
static wifi_ctrl_t ctrl_obj;
static wifi_rfc_dml_parameters_t rfc;
static int apply_by_name_calls, apply_by_name_ret, request_apply_ret, request_apply_calls;
static int converted_stops, report_calls, reported_applied;
static bool report_carried;
static wifi_mgr_t *get_wifimgr_obj(void) { return &mgr; }
static wifi_ctrl_t *get_wifictrl_obj(void) { return &ctrl_obj; }
static unsigned int getTotalNumberVAPs(void) { return 3; }
#define VAP_INDEX(cap, index) ((void)(cap), (index))
/* vaps 0, 1, 2: private 2.4, 5 and 6 GHz; 3: another vap of the 2.4 GHz radio */
static bool isVapPrivate(unsigned int index) { return index < 3; }
static unsigned int getRadioIndexFromAp(unsigned int index) { return (index == 3) ? 0 : index; }
static wifi_radio_operationParam_t radio_oper[MAX_NUM_RADIOS] = { { WIFI_FREQUENCY_2_4_BAND },
    { WIFI_FREQUENCY_5_BAND }, { WIFI_FREQUENCY_6_BAND } };
static wifi_radio_operationParam_t *get_wifidb_radio_map(unsigned int radio) { return &radio_oper[radio]; }
static void apply_wpa3_transition_encr_policy(wifi_vap_security_t *sec)
{ if (sec->mode == wifi_security_mode_wpa3_transition) sec->encr = wifi_encryption_aes_gcmp256; }
static char *getVAPName(unsigned int index)
{ static char names[3][32] = { "private_ssid_2g", "private_ssid_5g", "private_ssid_6g" }; return names[index]; }
static int webconfig_hal_vap_apply_by_name(wifi_ctrl_t *ctrl, webconfig_subdoc_decoded_data_t *data, char **names,
    unsigned int num)
{
    (void)ctrl; (void)data; assert(num == 3 && strcmp(names[0], "private_ssid_2g") == 0);
    apply_by_name_calls++;
    return apply_by_name_ret;
}
static wifi_rfc_dml_parameters_t *get_wifi_db_rfc_parameters(void) { return &rfc; }
static int webconfig_hal_repurposed_vap_request_apply(wifi_ctrl_t *ctrl, webconfig_subdoc_decoded_data_t *data)
{ (void)ctrl; request_apply_calls++; if (request_apply_ret == RETURN_OK && data->repurposed_vap == webconfig_repurposed_vap_enable) rfc.repurposed_vap_enable = true; return request_apply_ret; }
static void repurposed_security_set_converted(wifi_ctrl_t *ctrl, bool converted)
{ ctrl->repurposed_security_converted = converted; converted_stops += !converted; }
static bool repurposed_vap_request_report(wifi_ctrl_t *ctrl, webconfig_subdoc_decoded_data_t *data, bool applied)
{ (void)ctrl; (void)data; report_calls++; reported_applied = applied; return report_carried; }
'''

MAIN = r'''
static wifi_vap_security_t sec_of(wifi_security_modes_t mode)
{
    wifi_vap_security_t sec;

    memset(&sec, 0, sizeof(sec));
    sec.mode = mode;
    sec.encr = wifi_encryption_aes;
    sec.u.key.type = wifi_security_key_type_psk;
    sec.rekey_interval = 3600;
    snprintf(sec.u.key.key, sizeof(sec.u.key.key), "%s", "configured-pass");
    return sec;
}

/* the converted security of PRD 4.1.12 */
static void check_converted(const wifi_vap_security_t *sec)
{
    assert(sec->mode == wifi_security_mode_wpa3_transition && sec->mfp == wifi_mfp_cfg_optional);
    assert(sec->u.key.type == wifi_security_key_type_psk_sae && !sec->wpa3_transition_disable);
    assert(sec->encr == wifi_encryption_aes_gcmp256);
}

static void test_security_conversion(void)
{
    wifi_vap_security_t sec, original, configured = sec_of(wifi_security_mode_wpa2_personal);
    wifi_ctrl_t *ctrl = get_wifictrl_obj();
    unsigned int v;

    /* the feature disabled: nothing is converted */
    sec = configured;
    assert(!repurposed_vap_security_resolve(0, &sec, &original) && sec.mode == configured.mode);
    for (v = 0; v < 3; v++) {
        repurposed_security_mode_get(&configured, &ctrl->repurposed_security_original[v]);
    }
    ctrl->repurposed_security_converted = true;

    /* the configured WPA2-Personal, received: runs converted, wifidb keeps it */
    sec = configured;
    assert(repurposed_vap_security_resolve(0, &sec, &original));
    check_converted(&sec);
    assert(original.mode == wifi_security_mode_wpa2_personal && original.mfp == configured.mfp);
    assert(original.u.key.type == configured.u.key.type && original.encr == configured.encr);
    assert(strcmp(sec.u.key.key, "configured-pass") == 0 && sec.rekey_interval == 3600);
    /* its conversion received back (the cache, OVSM): the configured security is kept */
    original.mode = wifi_security_mode_none;
    assert(repurposed_vap_security_resolve(1, &sec, &original));
    check_converted(&sec);
    assert(original.mode == wifi_security_mode_wpa2_personal && original.mfp == configured.mfp);
    /* a new passphrase with it is kept for wifidb */
    snprintf(sec.u.key.key, sizeof(sec.u.key.key), "%s", "changed-pass");
    assert(repurposed_vap_security_resolve(0, &sec, &original));
    assert(strcmp(original.u.key.key, "changed-pass") == 0 && original.mode == wifi_security_mode_wpa2_personal);
    /* any other mode is a new configured security (the RSN override RFC), not converted */
    sec = sec_of(wifi_security_mode_wpa3_compatibility);
    assert(repurposed_vap_security_resolve(0, &sec, &original));
    assert(sec.mode == wifi_security_mode_wpa3_compatibility && original.mode == sec.mode);
    sec = sec_of(wifi_security_mode_wpa3_personal);
    assert(repurposed_vap_security_resolve(0, &sec, NULL) && sec.mode == wifi_security_mode_wpa3_personal);
    sec = sec_of(wifi_security_mode_none);
    assert(repurposed_vap_security_resolve(1, &sec, &original) && sec.mode == wifi_security_mode_none);
    /* a vap configured with a mode the conversion leaves as it is takes every received setting,
     * also a change of the same mode (an encryption change) */
    sec = sec_of(wifi_security_mode_wpa3_personal);
    sec.encr = wifi_encryption_aes_gcmp256;
    repurposed_security_mode_get(&sec, &ctrl->repurposed_security_original[1]);
    sec.encr = wifi_encryption_aes;
    assert(repurposed_vap_security_resolve(1, &sec, &original));
    assert(sec.mode == wifi_security_mode_wpa3_personal && sec.encr == wifi_encryption_aes);
    assert(original.encr == wifi_encryption_aes);
    repurposed_security_mode_get(&configured, &ctrl->repurposed_security_original[1]);
    /* 6 GHz and the other vaps run as configured */
    sec = configured;
    assert(!repurposed_vap_security_resolve(2, &sec, &original) && sec.mode == configured.mode);
    assert(!repurposed_vap_security_resolve(3, &sec, &original) && sec.mode == configured.mode);
    assert(!repurposed_vap_security_resolve(MAX_VAP, &sec, &original));

    /* the cache read back from wifidb (its configured security) */
    sec = configured;
    repurposed_vap_security_cache_convert(0, &sec);
    check_converted(&sec);
    sec = configured;
    repurposed_vap_security_cache_convert(2, &sec);
    assert(sec.mode == wifi_security_mode_wpa2_personal);
    ctrl->repurposed_security_converted = false;
    sec = configured;
    repurposed_vap_security_cache_convert(0, &sec);
    assert(sec.mode == wifi_security_mode_wpa2_personal);
}

#define P webconfig_subdoc_type_private
#define H webconfig_subdoc_type_home
#define UNCHANGED webconfig_repurposed_vap_unchanged
#define ENABLE webconfig_repurposed_vap_enable
#define DISABLE webconfig_repurposed_vap_disable

int main(void)
{
    const char *base = "\"private_ssid_2g\":{\"SSID\":\"Home\",\"Enable\":true,\"SSIDAdvertisementEnabled\":true}";
    static const char *objects[] = { "", ",\"Repurposed2GVap\":{\"Enabled\":true}",
        ",\"Repurposed2GVap\":{\"Enabled\":false}", ",\"Repurposed2GVap\":{\"Enabled\":\"x\"}",
        ",\"Repurposed2GVap\":true" };
    char blob[512];
    webconfig_subdoc_decoded_data_t data;
    wifi_ctrl_t *ctrl = get_wifictrl_obj();
    pErr ret;

    /* the privatessid and homessid blobs carry the private vaps only: a Repurposed2GVap object is
     * not read, the blob is applied as the stock handler does */
    for (unsigned int i = 0; i < sizeof(objects) / sizeof(objects[0]); i++) {
        for (int type = P; type <= H; type++) {
            int pushes = push_calls;
            snprintf(blob, sizeof(blob), "{%s%s}", base, objects[i]);
            ret = private_home_exec_common_handler(blob, "private_ssid", (webconfig_subdoc_type_t)type);
            assert(ret != NULL && ret->ErrorCode == 0);
            assert(push_calls == pushes + 1 && pushed_request == UNCHANGED && derive_calls == 0);
            free(ret);
        }
    }
    /* a private vap blob error and a queue failure are reported as before */
    blob_parse_ret = -1;
    ret = private_home_exec_common_handler(blob, "private_ssid", P);
    assert(ret != NULL && ret->ErrorCode == VALIDATION_FALIED);
    free(ret);
    blob_parse_ret = 0;
    push_ret = -1;
    ret = private_home_exec_common_handler(blob, "private_ssid", P);
    assert(ret != NULL && ret->ErrorCode == WIFI_HAL_FAILURE);
    free(ret);
    push_ret = 0;
    assert(private_home_exec_common_handler(NULL, "private_ssid", P) == NULL);

    /* the private apply: a failed private vap apply fails it as before; a request it carries is
     * reported as failed */
    memset(&data, 0, sizeof(data));
    apply_by_name_ret = RETURN_ERR;
    report_calls = 0;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_ERR && request_apply_calls == 0);
    assert(report_calls == 1 && reported_applied == 0);
    /* a request of the repurposed2gvap subdoc, refused to the cloud, is not queued again */
    report_carried = true;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_OK && request_apply_calls == 0);
    report_carried = false;
    apply_by_name_ret = RETURN_OK;
    /* a failed enable request is undone and not queued again */
    request_apply_ret = RETURN_ERR;
    data.repurposed_vap = ENABLE;
    apply_by_name_calls = 0;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_OK && apply_by_name_calls == 1);
    assert(rfc.repurposed_vap_enable == false);
    /* a failed WebPA disable, or a failed reconciliation, is queued again as before */
    data.repurposed_vap = DISABLE;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_ERR);
    data.repurposed_vap = UNCHANGED;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_ERR);
    /* a failed request of the repurposed2gvap subdoc is refused to the cloud, not queued again */
    report_carried = true;
    data.repurposed_vap = DISABLE;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_OK && reported_applied == 0);
    report_carried = false;
    /* an applied request is reported as applied */
    request_apply_ret = RETURN_OK;
    data.repurposed_vap = ENABLE;
    report_calls = 0;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_OK && rfc.repurposed_vap_enable);
    assert(report_calls == 1 && reported_applied == 1);
    /* the feature reset elsewhere (WiFi factory reset): the conversion stops before the apply */
    ctrl->repurposed_security_converted = true;
    rfc.repurposed_vap_enable = false;
    data.repurposed_vap = UNCHANGED;
    converted_stops = 0;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_OK);
    assert(converted_stops == 1 && !ctrl->repurposed_security_converted);
    rfc.repurposed_vap_enable = true;
    ctrl->repurposed_security_converted = true;
    converted_stops = 0;
    assert(webconfig_hal_private_vap_apply(ctrl, &data) == RETURN_OK && converted_stops == 0);
    ctrl->repurposed_security_converted = false;
    rfc.repurposed_vap_enable = false;

    /* the repurposed2gvap blob, as agreed with the cloud, with the keys webcfg appends: the object
     * and a boolean Enabled are required, Version and SubDocName are ignored. It is acknowledged
     * once its request is applied. */
    {
        static const struct { const char *obj; int error; bool enable; } cases[] = {
            { "\"Repurposed2GVap\":{\"Enabled\":true}", 0, true },
            { "\"Repurposed2GVap\":{\"Enabled\":false}", 0, false },
            { "\"Repurposed2GVap\":{}", VALIDATION_FALIED, false },
            { "\"Repurposed2GVap\":{\"Enabled\":\"true\"}", VALIDATION_FALIED, false },
            { "\"Repurposed2GVap\":{\"Enabled\":1}", VALIDATION_FALIED, false },
            { "\"Repurposed2GVap\":{\"Enabled\":null}", VALIDATION_FALIED, false },
            { "\"Repurposed2GVap\":true", VALIDATION_FALIED, false },
            { "\"Other\":{\"Enabled\":true}", VALIDATION_FALIED, false },
        };
        char sub[512];
#define SUBDOC(obj) snprintf(sub, sizeof(sub), "{\"Version\":\"1.0\",\"SubDocName\":\"repurposed2gvap\",%s," \
    "\"subdoc_name\":\"repurposed2gvap\",\"version\":1234567890,\"transaction_id\":4595}", obj)

        assert(strcmp(WIFI_REPURPOSED_VAP_SUBDOC, "repurposed2gvap") == 0);
        for (unsigned int i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
            int applies = apply_calls;
            SUBDOC(cases[i].obj);
            ret = wifi_repurposed_vap_exec_handler(sub);
            assert(ret != NULL && ret->ErrorCode == cases[i].error);
            if (cases[i].error == 0) {
                assert(apply_calls == applies + 1 && applied_enable == cases[i].enable);
                assert(applied_timeout == MAX_REPURPOSED_VAP_BLOB_APPLY_TIMEOUT);
            } else {
                assert(apply_calls == applies && strcmp(ret->ErrorMsg, "Invalid Repurposed2GVap") == 0);
            }
            free(ret);
        }
        /* no vap to repurpose: rejected, whatever the value */
        target_index = -1;
        SUBDOC(cases[1].obj);
        ret = wifi_repurposed_vap_exec_handler(sub);
        assert(ret != NULL && ret->ErrorCode == VALIDATION_FALIED && strstr(ret->ErrorMsg, "no vap to repurpose"));
        free(ret);
        target_index = 8;
        /* an enable whose repurposed vap cannot be derived is rejected; a disable is not derived */
        derive_ret = webconfig_error_decode;
        derive_calls = 0;
        SUBDOC(cases[0].obj);
        ret = wifi_repurposed_vap_exec_handler(sub);
        assert(ret != NULL && ret->ErrorCode == VALIDATION_FALIED && derive_calls == 1);
        assert(strstr(ret->ErrorMsg, "enable not applicable") != NULL);
        free(ret);
        SUBDOC(cases[1].obj);
        ret = wifi_repurposed_vap_exec_handler(sub);
        assert(ret != NULL && ret->ErrorCode == 0 && derive_calls == 1 && !applied_enable);
        free(ret);
        derive_ret = webconfig_error_none;
        /* not applied: failed (undone), not queued, or not in time */
        apply_ret = RETURN_ERR;
        SUBDOC(cases[0].obj);
        ret = wifi_repurposed_vap_exec_handler(sub);
        assert(ret != NULL && ret->ErrorCode == WIFI_HAL_FAILURE);
        assert(strcmp(ret->ErrorMsg, "Repurposed2GVap enable failed") == 0);
        free(ret);
        SUBDOC(cases[1].obj);
        ret = wifi_repurposed_vap_exec_handler(sub);
        assert(ret != NULL && strcmp(ret->ErrorMsg, "Repurposed2GVap disable failed") == 0);
        free(ret);
        apply_ret = ETIMEDOUT;
        ret = wifi_repurposed_vap_exec_handler(sub);
        assert(ret != NULL && ret->ErrorCode == WIFI_HAL_FAILURE);
        assert(strcmp(ret->ErrorMsg, "Repurposed2GVap not applied in time") == 0);
        free(ret);
        apply_ret = RETURN_OK;
        assert(wifi_repurposed_vap_exec_handler(NULL) == NULL);
    }

    test_security_conversion();
    printf("Repurposed2GVap tests passed\n");
    return 0;
}
'''


def check_registration():
    """The repurposed2gvap subdoc is registered with the webconfig framework, and webcfg can set
    its blob on the bus element (a string, as the other SubdocData elements)."""
    multidoc = (ROOT / 'source/core/wifi_multidoc_webconfig.c').read_text()
    rbus = (ROOT / 'source/core/wifi_ctrl_rbus_handlers.c').read_text()
    if not re.search(r'sub_docs\[\] = \{[^}]*\bWIFI_REPURPOSED_VAP_SUBDOC\b', multidoc):
        raise AssertionError('repurposed2gvap not in sub_docs[]')
    if not re.search(r'\{ WIFI_WEBCONFIG_REPURPOSED_VAP, bus_element_type_method,\s*'
                     r'\{ NULL, set_repurposed_vap_subdoc,[^}]*\}[^{]*\{ bus_data_type_string,', rbus):
        raise AssertionError('Device.WiFi.Repurposed2GVap.SubdocData bus element missing')
    if not re.search(r'executeBlobRequest = wifi_repurposed_vap_exec_handler;', multidoc):
        raise AssertionError('repurposed2gvap blob not handed to its exec handler')


def run():
    check_registration()
    bodies = [extract('source/webconfig/wifi_decoder.c', 'decode_repurposed_vap_object'),
              extract('source/core/wifi_multidoc_webconfig.c', 'private_home_exec_common_handler'),
              extract('source/core/wifi_multidoc_webconfig.c', 'wifi_repurposed_vap_exec_handler'),
              extract('source/core/wifi_ctrl_webconfig.c', 'webconfig_hal_private_vap_apply')]
    bodies += [extract('source/core/wifi_ctrl_webconfig.c', name) for name in (
        'is_repurposed_security_vap', 'repurposed_security_convert', 'repurposed_security_mode_get',
        'repurposed_security_mode_set', 'is_repurposed_security_converted_vap',
        'repurposed_vap_security_resolve',
        'repurposed_vap_security_cache_convert')]
    source = PREAMBLE + header_definitions() + TYPES + '\n'.join(bodies) + MAIN
    with tempfile.TemporaryDirectory(prefix='.repurposed-2g-vap-test-', dir=ROOT) as td:
        tmp = Path(td)
        src, exe = tmp / 'test.c', tmp / 'test'
        src.write_text(source)
        subprocess.run(['gcc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-fno-omit-frame-pointer', '-fno-sanitize-recover=all', '-I', str(ROOT / 'tests/deps'),
                        str(src), str(ROOT / 'tests/deps/cJSON.c'), '-o', str(exe)], check=True)
        result = subprocess.run([str(exe)], capture_output=True, text=True)
        if result.returncode != 0:
            print(result.stdout + result.stderr)
            raise SystemExit(result.returncode)
        print(result.stdout, end='')


if __name__ == '__main__':
    run()
