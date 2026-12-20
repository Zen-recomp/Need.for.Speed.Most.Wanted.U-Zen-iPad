// Link-only symbols for the controls shell. No guest entry point is executed.
#include "cafe/generated.h"

extern "C" {
const cafe::GuestFunction cafe_guest_functions[] = {{}};
const size_t cafe_guest_function_count = 0;
const cafe::GuestImport cafe_guest_imports[] = {{}};
const size_t cafe_guest_import_count = 0;
const cafe::ProgramInfo cafe_program_info{};

#define EMPTY_ORIGINAL(address) void sub_##address##_orig(cafe::PPCContext&, uint8_t*) {}
EMPTY_ORIGINAL(020BDDC4)
EMPTY_ORIGINAL(026D0764)
EMPTY_ORIGINAL(02BB1BA0)
EMPTY_ORIGINAL(02BB3208)
EMPTY_ORIGINAL(02CA0B3C)
EMPTY_ORIGINAL(02CA4430)
EMPTY_ORIGINAL(02CA865C)
EMPTY_ORIGINAL(02CE4B14)
EMPTY_ORIGINAL(02FC884C)
EMPTY_ORIGINAL(0328B27C)
EMPTY_ORIGINAL(0328D158)
EMPTY_ORIGINAL(0328D360)
EMPTY_ORIGINAL(0328D570)
#undef EMPTY_ORIGINAL
}
