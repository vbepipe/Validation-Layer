<<<FILE fee.py>>>
"""Evaluate fee formulas written by untrusted merchants.

Each formula is parsed and evaluated in one left-to-right pass with explicit
stacks (operator precedence parsing), so nesting depth is limited by memory and
never by recursion. While an operand is being skipped, or after a runtime error,
`live` is false: parsing continues, so that static errors are still found, but
nothing is computed and zeros stand in for the values.
"""

import io
import operator
import re
import sys

INT_MIN = -(2**63)
INT_MAX = 2**63 - 1

END = "\n"  # cannot occur inside a line, so it is a safe end-of-formula token
find_tokens = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|\|\||&&|[<>=!]=|[^ \t]"
).findall
DIGITS = frozenset("0123456789")
NAME_START = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")

# Operator codes are ordered by precedence, 16 per level. An operator is reduced
# while its code is at least the "floor" of the token that follows it.
# QUESTION, COLON, OR and AND are stored as code + 1 if they were met while live.
LINE, OPEN, CALL, QUESTION = 0, 1, 2, 4
COLON = 16
OR = 32
AND = 48
EQ, NE = 64, 65
LT, LE, GT, GE = 80, 81, 82, 83
ADD, SUB = 96, 97
MUL, DIV, MOD = 112, 113, 114
NEG, NOT = 128, 129

PREFIX = {"-": NEG, "!": NOT, "(": OPEN}

# Token in operator position -> (floor, operator code or None for punctuation).
INFIX = {
    "||": (OR, OR),
    "&&": (AND, AND),
    "==": (EQ, EQ),
    "!=": (EQ, NE),
    "<": (LT, LT),
    "<=": (LT, LE),
    ">": (LT, GT),
    ">=": (LT, GE),
    "+": (ADD, ADD),
    "-": (ADD, SUB),
    "*": (MUL, MUL),
    "/": (MUL, DIV),
    "%": (MUL, MOD),
    "?": (OR, None),
    ":": (COLON, None),
    ",": (COLON, None),
    ")": (COLON, None),
    END: (COLON, None),
}


def divide(a, b):
    quotient = abs(a) // abs(b)
    return quotient if (a < 0) == (b < 0) else -quotient


def remainder(a, b):
    rest = abs(a) % abs(b)
    return -rest if a < 0 else rest


def muldiv(args):
    a, b, c = args
    product = a * b
    quotient, rest = divmod(abs(product), abs(c))
    twice = 2 * rest
    if twice > abs(c) or (twice == abs(c) and quotient & 1):
        quotient += 1
    return quotient if (product < 0) == (c < 0) else -quotient


# These raise ZeroDivisionError for DIVZERO; the caller checks the range.
ARITHMETIC = {
    EQ: operator.eq,
    NE: operator.ne,
    LT: operator.lt,
    LE: operator.le,
    GT: operator.gt,
    GE: operator.ge,
    ADD: operator.add,
    SUB: operator.sub,
    MUL: operator.mul,
    DIV: divide,
    MOD: remainder,
}

# Name -> (required argument count or None for "one or more", implementation).
FUNCTIONS = {
    "min": (None, min),
    "max": (None, max),
    "abs": (1, lambda args: abs(args[0])),
    "muldiv": (3, muldiv),
}


def parse_literal(digits):
    """Return the value, or None if it is above INT_MAX."""
    if len(digits) > 18:
        digits = digits.lstrip("0") or "0"
        if len(digits) > 19:
            return None
    value = int(digits)
    return value if value <= INT_MAX else None


def evaluate(text, variables):
    tokens = find_tokens(text)
    tokens.append(END)

    values = []
    ops = [LINE]
    calls = []  # name, token position and value-stack height of each open call
    live = True
    fault = None  # first runtime error
    static_error = None  # leftmost static error, found at token static_at
    static_at = len(tokens)
    want_operand = True

    stream = enumerate(tokens)
    for at, token in stream:
        if want_operand:
            first = token[0]
            if first in DIGITS:
                value = parse_literal(token)
                if value is None:
                    value = 0
                    if at < static_at:
                        static_error, static_at = "OVERFLOW", at
                values.append(value)
                want_operand = False
            elif first in NAME_START:
                if tokens[at + 1] == "(":
                    next(stream)
                    ops.append(CALL)
                    calls += (token, at, len(values))
                    known = token in FUNCTIONS
                else:
                    known = token in variables
                    values.append(variables[token] if known else 0)
                    want_operand = False
                if not known and at < static_at:
                    static_error, static_at = "NAME", at
            elif token in PREFIX:
                ops.append(PREFIX[token])
            else:
                return "ERR SYNTAX"
            continue

        rule = INFIX.get(token)
        if rule is None:
            return "ERR SYNTAX"
        floor, code = rule

        while ops[-1] >= floor:
            op = ops.pop()
            if op >= NEG:
                if live:
                    if op == NOT:
                        values[-1] = not values[-1]
                    elif values[-1] == INT_MIN:
                        fault, live = "OVERFLOW", False
                    else:
                        values[-1] = -values[-1]
            elif op >= EQ:
                right = values.pop()
                if live:
                    try:
                        result = ARITHMETIC[op](values[-1], right)
                    except ZeroDivisionError:
                        fault, live = "DIVZERO", False
                    else:
                        if INT_MIN <= result <= INT_MAX:
                            values[-1] = result
                        else:
                            fault, live = "OVERFLOW", False
            elif op >= OR:
                right = values.pop()
                if op & 1:
                    left = values[-1]
                    values[-1] = bool(left and right if op >= AND else left or right)
                    live = fault is None
            else:  # a finished conditional: condition, middle, right
                right = values.pop()
                middle = values.pop()
                values[-1] = middle if values[-1] else right
                live = bool(op & 1) and fault is None

        if code is not None:
            if code >= EQ:
                ops.append(code)
            else:
                ops.append(code + live)
                if live:
                    live = bool(values[-1]) == (code == AND)
            want_operand = True
        elif token == ")":
            top = ops.pop()
            if top == CALL:
                base = calls.pop()
                name_at = calls.pop()
                arity, function = FUNCTIONS.get(calls.pop(), (None, None))
                args = values[base:]
                del values[base:]
                result = 0
                if arity is not None and len(args) != arity:
                    if name_at < static_at:
                        static_error, static_at = "ARITY", name_at
                elif live and function is not None:
                    try:
                        result = function(args)
                    except ZeroDivisionError:
                        fault, live = "DIVZERO", False
                    if not INT_MIN <= result <= INT_MAX:
                        fault, live = "OVERFLOW", False
                        result = 0
                values.append(result)
            elif top != OPEN:
                return "ERR SYNTAX"
        elif token == ",":
            if ops[-1] != CALL:
                return "ERR SYNTAX"
            want_operand = True
        elif token == "?":
            ops.append(QUESTION + live)
            live = live and bool(values[-1])
            want_operand = True
        elif token == ":":
            was_live = ops[-1] - QUESTION
            if was_live not in (0, 1):
                return "ERR SYNTAX"
            ops[-1] = COLON + was_live
            live = was_live == 1 and fault is None and not values[-2]
            want_operand = True
        elif ops[-1] != LINE:  # END inside an open bracket or conditional
            return "ERR SYNTAX"

    if static_error or fault:
        return f"ERR {static_error or fault}"
    return f"OK {int(values[0])}"  # int() turns the bool of a comparison into 0 or 1


def parse_variables(line):
    variables = {}
    for pair in line.split():
        name, _, value = pair.partition("=")
        variables[name] = int(value)
    return variables


def main():
    lines = io.BytesIO(sys.stdin.buffer.read())
    variables = parse_variables(lines.readline().decode("latin-1"))
    results = []
    # Millions of tiny lines fit in the input, but few of them can be distinct.
    tiny = {}
    for raw in lines:
        text = raw.decode("latin-1").removesuffix("\n")
        if len(text) <= 2:
            result = tiny.get(text)
            if result is None:
                result = tiny[text] = evaluate(text, variables)
        else:
            result = evaluate(text, variables)
        results.append(result)
        if len(results) >= 100_000:
            sys.stdout.write("\n".join(results) + "\n")
            results.clear()
    if results:
        sys.stdout.write("\n".join(results) + "\n")


if __name__ == "__main__":
    main()
<<<END>>>

<<<FILE unframe.c>>>
/*
 * Decode a stream of hostile binary frames from standard input.
 *
 * Stored bodies are checksummed as they stream past. Compressed bodies are
 * buffered, because their CRC must be verified before they are decoded. All
 * buffers are static: their pages become resident only when they are touched,
 * so memory follows the bytes received and never the lengths a frame claims.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#if defined(__x86_64__) && defined(__GNUC__)
#include <nmmintrin.h>
#define HAVE_SSE42_PATH 1
#endif

#define MAX_LENGTH 16777216u
#define INPUT_SIZE (128u * 1024u)
#define MAX_VARINT_BYTES 5u
#define MAX_HEADER_BYTES (3u + 2u * MAX_VARINT_BYTES)
#define CRC_INIT 0xFFFFFFFFu

enum status {
    FRAME_OK,
    ERR_TRUNC,
    ERR_MAGIC,
    ERR_FLAG,
    ERR_VARINT,
    ERR_LIMIT,
    ERR_CRC,
    ERR_BODY
};

static const char *const status_names[] = {
    "OK", "TRUNC", "MAGIC", "FLAG", "VARINT", "LIMIT", "CRC", "BODY"};

/* ---- CRC-32C ----------------------------------------------------------- */

static uint32_t crc_table[8][256];

static void crc_build_table(void)
{
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t crc = i;
        for (int bit = 0; bit < 8; bit++)
            crc = (crc >> 1) ^ ((crc & 1u) ? 0x82F63B78u : 0u);
        crc_table[0][i] = crc;
    }
    for (int k = 1; k < 8; k++)
        for (int i = 0; i < 256; i++) {
            uint32_t prev = crc_table[k - 1][i];
            crc_table[k][i] = (prev >> 8) ^ crc_table[0][prev & 255u];
        }
}

static uint32_t load_le32(const unsigned char *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
           (uint32_t)p[3] << 24;
}

static uint32_t crc_update_portable(uint32_t crc, const unsigned char *p, size_t n)
{
    for (; n >= 8; n -= 8, p += 8) {
        uint32_t lo = crc ^ load_le32(p);
        uint32_t hi = load_le32(p + 4);
        crc = crc_table[7][lo & 255u] ^ crc_table[6][(lo >> 8) & 255u] ^
              crc_table[5][(lo >> 16) & 255u] ^ crc_table[4][lo >> 24] ^
              crc_table[3][hi & 255u] ^ crc_table[2][(hi >> 8) & 255u] ^
              crc_table[1][(hi >> 16) & 255u] ^ crc_table[0][hi >> 24];
    }
    for (; n > 0; n--, p++)
        crc = (crc >> 8) ^ crc_table[0][(crc ^ *p) & 255u];
    return crc;
}

#ifdef HAVE_SSE42_PATH
__attribute__((target("sse4.2")))
static uint32_t crc_update_sse42(uint32_t crc, const unsigned char *p, size_t n)
{
    uint64_t wide = crc;
    for (; n >= 8; n -= 8, p += 8) {
        uint64_t word;
        memcpy(&word, p, sizeof word);
        wide = _mm_crc32_u64(wide, word);
    }
    crc = (uint32_t)wide;
    for (; n > 0; n--, p++)
        crc = _mm_crc32_u8(crc, *p);
    return crc;
}
#endif

static uint32_t (*crc_update)(uint32_t, const unsigned char *, size_t) =
    crc_update_portable;

static void crc_setup(void)
{
    crc_build_table();
#ifdef HAVE_SSE42_PATH
    __builtin_cpu_init();
    if (__builtin_cpu_supports("sse4.2"))
        crc_update = crc_update_sse42;
#endif
}

/* ---- Input ------------------------------------------------------------- */

static unsigned char input[INPUT_SIZE];
static size_t input_pos;
static size_t input_len;
static uint64_t input_base; /* stream offset of input[0] */
static bool input_ended;

/* Make at least one byte available; return how many are, or 0 at the end. */
static size_t input_available(void)
{
    if (input_pos == input_len && !input_ended) {
        input_base += input_len;
        input_pos = 0;
        input_len = fread(input, 1, sizeof input, stdin);
        input_ended = input_len == 0;
    }
    return input_len - input_pos;
}

static bool next_byte(unsigned char *byte)
{
    if (input_available() == 0)
        return false;
    *byte = input[input_pos++];
    return true;
}

/* ---- Frames ------------------------------------------------------------ */

static unsigned char body[MAX_LENGTH];
static unsigned char decoded[MAX_LENGTH];

struct header {
    unsigned char bytes[MAX_HEADER_BYTES];
    size_t size;
    bool compressed;
    uint32_t decoded_length;
    uint32_t body_length;
};

static bool header_byte(struct header *h, unsigned char *byte)
{
    if (!next_byte(byte))
        return false;
    h->bytes[h->size++] = *byte;
    return true;
}

static enum status read_varint(struct header *h, uint32_t *result)
{
    uint64_t value = 0;
    for (unsigned i = 0; i < MAX_VARINT_BYTES; i++) {
        unsigned char byte;
        if (!header_byte(h, &byte))
            return ERR_TRUNC;
        value |= (uint64_t)(byte & 0x7Fu) << (7u * i);
        if ((byte & 0x80u) == 0) {
            if (byte == 0 && i > 0)
                return ERR_VARINT;
            if (value > MAX_LENGTH)
                return ERR_LIMIT;
            *result = (uint32_t)value;
            return FRAME_OK;
        }
    }
    return ERR_VARINT;
}

static enum status read_header(struct header *h)
{
    unsigned char first, second, flag;

    if (!header_byte(h, &first) || !header_byte(h, &second))
        return ERR_TRUNC;
    if (first != 0x4D || second != 0x31)
        return ERR_MAGIC;
    if (!header_byte(h, &flag))
        return ERR_TRUNC;
    if (flag > 1)
        return ERR_FLAG;
    h->compressed = flag == 1;

    enum status status = read_varint(h, &h->decoded_length);
    if (status == FRAME_OK)
        status = read_varint(h, &h->body_length);
    return status;
}

/* Expand body[0..body_length) into decoded[]; false if it is invalid. */
static bool decompress(size_t body_length, size_t decoded_length)
{
    size_t in = 0, out = 0;

    while (in < body_length) {
        size_t tag = body[in++];
        if (tag < 128) {
            size_t count = tag + 1;
            if (count > body_length - in || count > decoded_length - out)
                return false;
            memcpy(decoded + out, body + in, count);
            in += count;
            out += count;
        } else {
            size_t count = tag - 128 + 4;
            if (body_length - in < 2 || count > decoded_length - out)
                return false;
            size_t distance = (size_t)body[in] | (size_t)body[in + 1] << 8;
            in += 2;
            if (distance == 0 || distance > out)
                return false;
            if (distance >= count) {
                memcpy(decoded + out, decoded + out - distance, count);
                out += count;
            } else {
                for (; count > 0; count--, out++)
                    decoded[out] = decoded[out - distance];
            }
        }
    }
    return out == decoded_length;
}

static enum status read_frame(uint32_t *decoded_length, uint32_t *decoded_crc)
{
    struct header h = {0};
    enum status status = read_header(&h);
    if (status != FRAME_OK)
        return status;

    uint32_t frame_crc = crc_update(CRC_INIT, h.bytes, h.size);
    uint32_t data_crc = CRC_INIT;
    size_t received = 0;
    while (received < h.body_length) {
        size_t chunk = input_available();
        if (chunk == 0)
            return ERR_TRUNC;
        if (chunk > h.body_length - received)
            chunk = h.body_length - received;
        const unsigned char *bytes = input + input_pos;
        frame_crc = crc_update(frame_crc, bytes, chunk);
        if (h.compressed)
            memcpy(body + received, bytes, chunk);
        else
            data_crc = crc_update(data_crc, bytes, chunk);
        input_pos += chunk;
        received += chunk;
    }

    unsigned char trailer[4];
    for (size_t i = 0; i < sizeof trailer; i++)
        if (!next_byte(&trailer[i]))
            return ERR_TRUNC;
    if (load_le32(trailer) != ~frame_crc)
        return ERR_CRC;

    if (h.compressed) {
        if (!decompress(h.body_length, h.decoded_length))
            return ERR_BODY;
        data_crc = crc_update(CRC_INIT, decoded, h.decoded_length);
    } else if (h.body_length != h.decoded_length) {
        return ERR_BODY;
    }
    *decoded_length = h.decoded_length;
    *decoded_crc = ~data_crc;
    return FRAME_OK;
}

/* ---- Output ------------------------------------------------------------ */

static char *put_decimal(char *p, uint64_t value)
{
    char digits[20];
    size_t n = 0;
    do {
        digits[n++] = (char)('0' + (int)(value % 10));
        value /= 10;
    } while (value > 0);
    while (n > 0)
        *p++ = digits[--n];
    return p;
}

/* Hand-formatted: a stream of tiny frames prints tens of millions of lines. */
static void print_frame(uint64_t index, uint32_t length, uint32_t crc)
{
    char line[64];
    char *p = put_decimal(line, index);
    *p++ = ' ';
    p = put_decimal(p, length);
    *p++ = ' ';
    for (int shift = 28; shift >= 0; shift -= 4)
        *p++ = "0123456789abcdef"[(crc >> shift) & 15u];
    *p++ = '\n';
    fwrite(line, 1, (size_t)(p - line), stdout);
}

int main(void)
{
    crc_setup();

    enum status status = FRAME_OK;
    uint64_t frame_start = 0;
    for (uint64_t index = 0; input_available() > 0; index++) {
        uint32_t length = 0, crc = 0;
        frame_start = input_base + input_pos;
        status = read_frame(&length, &crc);
        if (status != FRAME_OK)
            break;
        print_frame(index, length, crc);
    }

    if (status == FRAME_OK)
        fputs("OK\n", stdout);
    else
        printf("ERR %s %llu\n", status_names[status], (unsigned long long)frame_start);
    bool written = fflush(stdout) == 0 && !ferror(stdout);

    /* Consume the rest, so that the writer does not see a broken pipe. */
    while (input_available() > 0)
        input_pos = input_len;
    return written ? 0 : 1;
}
<<<END>>>

<<<FILE match.cpp>>>
// Price-time priority matching engine.
//
// Every operation has a bound that does not depend on how an attacker arranges
// the book: best prices come from a 64-way bitmap tree, fill-or-kill checks from
// Fenwick trees per side and account, and ids are looked up with a seeded hash.
#include <array>
#include <bit>
#include <charconv>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <limits>
#include <random>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace {

constexpr std::uint64_t kMaxId = std::numeric_limits<std::int64_t>::max();
constexpr std::uint32_t kMaxAccount = 64;
constexpr std::uint32_t kMaxPrice = 100'000;
constexpr std::uint32_t kMaxQuantity = 1'000'000'000;

enum Side : std::uint8_t { kBuy = 0, kSell = 1 };

constexpr Side opposite(Side side) { return side == kBuy ? kSell : kBuy; }

class Output {
public:
    template <typename... Numbers>
    void line(char tag, Numbers... numbers) {
        buffer_ += tag;
        (number(numbers), ...);
        end_line();
    }

    void error(std::uint64_t id, std::string_view code) {
        buffer_ += 'E';
        number(id);
        buffer_ += ' ';
        buffer_ += code;
        end_line();
    }

    bool flush() {
        const bool written =
            std::fwrite(buffer_.data(), 1, buffer_.size(), stdout) == buffer_.size();
        buffer_.clear();
        return std::fflush(stdout) == 0 && written;
    }

private:
    void number(std::uint64_t value) {
        std::array<char, 24> digits{};
        const auto end = std::to_chars(digits.data(), digits.data() + digits.size(), value);
        buffer_ += ' ';
        buffer_.append(digits.data(), static_cast<std::size_t>(end.ptr - digits.data()));
    }

    void end_line() {
        buffer_ += '\n';
        if (buffer_.size() >= 65'536) flush();
    }

    std::string buffer_;
};

// A set of prices with constant-time minimum and maximum. Price 0 means "none".
class PriceSet {
public:
    void insert(std::uint32_t price) {
        low_[price >> 6] |= bit(price);
        middle_[price >> 12] |= bit(price >> 6);
        top_ |= bit(price >> 12);
    }

    void erase(std::uint32_t price) {
        if ((low_[price >> 6] &= ~bit(price)) != 0) return;
        if ((middle_[price >> 12] &= ~bit(price >> 6)) != 0) return;
        top_ &= ~bit(price >> 12);
    }

    std::uint32_t lowest() const {
        if (top_ == 0) return 0;
        const std::uint32_t a = first(top_);
        const std::uint32_t b = a * 64 + first(middle_[a]);
        return b * 64 + first(low_[b]);
    }

    std::uint32_t highest() const {
        if (top_ == 0) return 0;
        const std::uint32_t a = last(top_);
        const std::uint32_t b = a * 64 + last(middle_[a]);
        return b * 64 + last(low_[b]);
    }

private:
    static std::uint64_t bit(std::uint32_t n) { return std::uint64_t{1} << (n & 63); }
    static std::uint32_t first(std::uint64_t word) {
        return static_cast<std::uint32_t>(std::countr_zero(word));
    }
    static std::uint32_t last(std::uint64_t word) {
        return 63 - static_cast<std::uint32_t>(std::countl_zero(word));
    }

    std::array<std::uint64_t, (kMaxPrice >> 6) + 1> low_{};
    std::array<std::uint64_t, (kMaxPrice >> 12) + 1> middle_{};
    std::uint64_t top_ = 0;
};

// Resting quantity by price, per side, for each account and for everybody.
class Depth {
public:
    Depth() : cells_(std::size_t{2} * kColumns * kRows) {}

    void add(Side side, std::uint32_t account, std::uint32_t price, std::int64_t delta) {
        add_column(side, kEverybody, price, delta);
        add_column(side, account, price, delta);
    }

    // Quantity resting on `side`, at `limit` or better for the incoming order,
    // that does not belong to `account`.
    std::int64_t tradable(Side side, std::uint32_t account, std::uint32_t limit) const {
        return crossing(side, kEverybody, limit) - crossing(side, account, limit);
    }

private:
    static constexpr std::uint32_t kEverybody = 0;
    static constexpr std::size_t kColumns = kMaxAccount + 1;
    static constexpr std::size_t kRows = kMaxPrice + 1;

    static std::size_t column(Side side, std::uint32_t account) {
        return (std::size_t{side} * kColumns + account) * kRows;
    }

    void add_column(Side side, std::uint32_t account, std::uint32_t price, std::int64_t delta) {
        totals_[side][account] += delta;
        std::int64_t* cells = cells_.data() + column(side, account);
        for (std::uint32_t i = price; i <= kMaxPrice; i += i & (~i + 1)) cells[i] += delta;
    }

    std::int64_t up_to(Side side, std::uint32_t account, std::uint32_t price) const {
        const std::int64_t* cells = cells_.data() + column(side, account);
        std::int64_t sum = 0;
        for (std::uint32_t i = price; i > 0; i &= i - 1) sum += cells[i];
        return sum;
    }

    std::int64_t crossing(Side side, std::uint32_t account, std::uint32_t limit) const {
        return side == kSell ? up_to(side, account, limit)
                             : totals_[side][account] - up_to(side, account, limit - 1);
    }

    std::vector<std::int64_t> cells_;
    std::array<std::array<std::int64_t, kColumns>, 2> totals_{};
};

// Keyed, so that chosen ids cannot be made to share buckets.
class SeededHash {
public:
    SeededHash() : before_(random_word()), between_(random_word()) {}

    std::size_t operator()(std::uint64_t id) const noexcept {
        std::uint64_t x = id ^ before_;
        x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
        x ^= between_;
        x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
        return static_cast<std::size_t>(x ^ (x >> 31));
    }

private:
    static std::uint64_t random_word() {
        const auto now = std::chrono::steady_clock::now().time_since_epoch().count();
        std::uint64_t word = static_cast<std::uint64_t>(now) * 0x9e3779b97f4a7c15ULL;
        try {
            std::random_device device;
            word ^= (std::uint64_t{device()} << 32) ^ device();
        } catch (const std::exception&) {
            // No entropy source: the clock alone has to do.
        }
        return word;
    }

    std::uint64_t before_;
    std::uint64_t between_;
};

// Reads the fields of one command. Any mismatch makes ok() false for good.
class Fields {
public:
    explicit Fields(std::string_view text) : rest_(text) {}

    // A space, then a number from 1 to max without sign or leading zeros.
    std::uint64_t number(std::uint64_t max) {
        space();
        std::uint64_t value = 0;
        std::size_t size = 0;
        while (size < rest_.size() && rest_[size] >= '0' && rest_[size] <= '9') {
            if (size == 19) return fail();  // 19 digits always fit in 64 bits
            value = value * 10 + static_cast<std::uint64_t>(rest_[size] - '0');
            ++size;
        }
        if (size == 0 || rest_[0] == '0' || value > max) return fail();
        rest_.remove_prefix(size);
        return value;
    }

    // A space, then one of the given characters.
    char one_of(std::string_view choices) {
        space();
        if (rest_.empty() || choices.find(rest_[0]) == std::string_view::npos) {
            fail();
            return '\0';
        }
        const char choice = rest_[0];
        rest_.remove_prefix(1);
        return choice;
    }

    bool finished() const { return ok_ && rest_.empty(); }

private:
    void space() {
        if (rest_.empty() || rest_[0] != ' ') fail();
        else rest_.remove_prefix(1);
    }

    std::uint64_t fail() {
        ok_ = false;
        rest_ = {};
        return 0;
    }

    std::string_view rest_;
    bool ok_ = true;
};

struct Order {
    std::uint64_t id = 0;
    std::uint32_t quantity = 0;
    std::uint32_t price = 0;
    std::uint32_t previous = 0;  // neighbours in the price level; slot 0 means none
    std::uint32_t next = 0;
    std::uint8_t account = 0;
    Side side = kBuy;
    bool resting = false;
};

class Engine {
public:
    explicit Engine(Output& out) : out_(out), orders_(1), levels_(2 * (kMaxPrice + 1)) {}

    void execute(std::string_view line) {
        const char command = line.empty() ? '\0' : line[0];
        Fields fields(line.substr(line.empty() ? 0 : 1));
        if (command == 'N') {
            Order order;
            order.id = fields.number(kMaxId);
            order.account = static_cast<std::uint8_t>(fields.number(kMaxAccount));
            order.side = fields.one_of("BS") == 'B' ? kBuy : kSell;
            order.price = static_cast<std::uint32_t>(fields.number(kMaxPrice));
            order.quantity = static_cast<std::uint32_t>(fields.number(kMaxQuantity));
            const char type = fields.one_of("GIFP");
            if (fields.finished()) return create(order, type);
        } else if (command == 'C') {
            const std::uint64_t id = fields.number(kMaxId);
            if (fields.finished()) return cancel(id);
        } else if (command == 'R') {
            const std::uint64_t id = fields.number(kMaxId);
            const auto price = static_cast<std::uint32_t>(fields.number(kMaxPrice));
            const auto quantity = static_cast<std::uint32_t>(fields.number(kMaxQuantity));
            if (fields.finished()) return replace(id, price, quantity);
        }
        out_.error(0, "BAD");
    }

private:
    struct Level {
        std::uint32_t head = 0;
        std::uint32_t tail = 0;
    };

    void create(const Order& order, char type) {
        const auto slot = static_cast<std::uint32_t>(orders_.size());
        if (!slots_.try_emplace(order.id, slot).second) {
            out_.error(order.id, "DUP");
            return;
        }
        orders_.push_back(order);
        submit(slot, type);
    }

    void cancel(std::uint64_t id) {
        const std::uint32_t slot = find_resting(id);
        if (slot == 0) return;
        out_.line('X', id, orders_[slot].quantity);
        remove(slot);
    }

    void replace(std::uint64_t id, std::uint32_t price, std::uint32_t quantity) {
        const std::uint32_t slot = find_resting(id);
        if (slot == 0) return;
        Order& order = orders_[slot];
        if (price == order.price && quantity <= order.quantity) {
            reduce(order, order.quantity - quantity);
            out_.line('A', id, quantity);
            return;
        }
        remove(slot);
        order.price = price;
        order.quantity = quantity;
        submit(slot, 'G');
    }

    void submit(std::uint32_t slot, char type) {
        Order& order = orders_[slot];
        const bool killed =
            (type == 'P' && best_match(order) != 0) ||
            (type == 'F' && depth_.tradable(opposite(order.side), order.account, order.price) <
                                std::int64_t{order.quantity});
        if (!killed) match(order);

        if (order.quantity == 0) {
            out_.line('D', order.id);
        } else if (!killed && (type == 'G' || type == 'P')) {
            rest(slot);
            out_.line('A', order.id, order.quantity);
        } else {
            out_.line('X', order.id, order.quantity);
        }
    }

    void match(Order& incoming) {
        while (incoming.quantity > 0) {
            const std::uint32_t price = best_match(incoming);
            if (price == 0) return;
            const std::uint32_t slot = level(opposite(incoming.side), price).head;
            Order& resting = orders_[slot];
            if (resting.account == incoming.account) {
                out_.line('X', resting.id, resting.quantity);
                remove(slot);
                continue;
            }
            const std::uint32_t traded =
                resting.quantity < incoming.quantity ? resting.quantity : incoming.quantity;
            out_.line('T', resting.id, incoming.id, price, traded);
            incoming.quantity -= traded;
            reduce(resting, traded);
            if (resting.quantity == 0) remove(slot);
        }
    }

    // The best opposite price that the order could trade at, or 0.
    std::uint32_t best_match(const Order& order) const {
        if (order.side == kBuy) {
            const std::uint32_t ask = prices_[kSell].lowest();
            return ask <= order.price ? ask : 0;
        }
        const std::uint32_t bid = prices_[kBuy].highest();
        return bid >= order.price ? bid : 0;
    }

    // The slot of a resting order; otherwise reports UNKNOWN and returns 0.
    std::uint32_t find_resting(std::uint64_t id) {
        const auto found = slots_.find(id);
        if (found != slots_.end() && orders_[found->second].resting) return found->second;
        out_.error(id, "UNKNOWN");
        return 0;
    }

    Level& level(Side side, std::uint32_t price) {
        return levels_[std::size_t{side} * (kMaxPrice + 1) + price];
    }

    void rest(std::uint32_t slot) {
        Order& order = orders_[slot];
        Level& queue = level(order.side, order.price);
        order.resting = true;
        order.previous = queue.tail;
        order.next = 0;
        if (queue.tail != 0) {
            orders_[queue.tail].next = slot;
        } else {
            queue.head = slot;
            prices_[order.side].insert(order.price);
        }
        queue.tail = slot;
        depth_.add(order.side, order.account, order.price, order.quantity);
    }

    void reduce(Order& order, std::uint32_t quantity) {
        if (quantity == 0) return;
        order.quantity -= quantity;
        depth_.add(order.side, order.account, order.price, -std::int64_t{quantity});
    }

    void remove(std::uint32_t slot) {
        Order& order = orders_[slot];
        reduce(order, order.quantity);
        Level& queue = level(order.side, order.price);
        (order.previous != 0 ? orders_[order.previous].next : queue.head) = order.next;
        (order.next != 0 ? orders_[order.next].previous : queue.tail) = order.previous;
        if (queue.head == 0) prices_[order.side].erase(order.price);
        order.resting = false;
    }

    Output& out_;
    std::vector<Order> orders_;  // one per well-formed new order; slot 0 is unused
    std::vector<Level> levels_;
    std::array<PriceSet, 2> prices_;
    Depth depth_;
    std::unordered_map<std::uint64_t, std::uint32_t, SeededHash> slots_;
};

std::string read_input() {
    std::string data;
    std::vector<char> chunk(1 << 16);
    std::size_t size = 0;
    while ((size = std::fread(chunk.data(), 1, chunk.size(), stdin)) > 0) {
        data.append(chunk.data(), size);
    }
    return data;
}

}  // namespace

int main() {
    const std::string input = read_input();
    Output out;
    Engine engine(out);
    std::string_view rest = input;
    while (!rest.empty()) {
        const std::size_t end = rest.find('\n');
        engine.execute(rest.substr(0, end));
        rest.remove_prefix(end == std::string_view::npos ? rest.size() : end + 1);
    }
    return out.flush() ? 0 : 1;
}
<<<END>>>

<<<FILE recover.rs>>>
//! Recover a database from its write-ahead log after a crash.
#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::io::{self, BufWriter, Read, Write};
use std::process::ExitCode;

const MAX_PAYLOAD: u32 = 1 << 20;
const RECORD_HEADER: usize = 8;
const PAYLOAD_HEADER: usize = 9;

const BEGIN: u8 = 1;
const PUT: u8 = 2;
const DELETE: u8 = 3;
const COMMIT: u8 = 4;
const ABORT: u8 = 5;

fn le_u32(bytes: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([bytes[at], bytes[at + 1], bytes[at + 2], bytes[at + 3]])
}

// ---- CRC-32 (IEEE, reflected) ---------------------------------------------

struct Crc {
    tables: [[u32; 256]; 8],
}

impl Crc {
    fn new() -> Self {
        let mut tables = [[0u32; 256]; 8];
        for i in 0..256 {
            let mut crc = i as u32;
            for _ in 0..8 {
                crc = (crc >> 1) ^ if crc & 1 == 1 { 0xEDB8_8320 } else { 0 };
            }
            tables[0][i] = crc;
        }
        for k in 1..8 {
            for i in 0..256 {
                let previous = tables[k - 1][i];
                tables[k][i] = (previous >> 8) ^ tables[0][(previous & 255) as usize];
            }
        }
        Crc { tables }
    }

    fn byte(&self, state: u32, byte: u8) -> u32 {
        (state >> 8) ^ self.tables[0][((state ^ u32::from(byte)) & 255) as usize]
    }

    /// Feed four bytes, given as a little-endian word.
    fn word(&self, state: u32, word: u32) -> u32 {
        let [a, b, c, d] = (state ^ word).to_le_bytes();
        let t = &self.tables;
        t[3][a as usize] ^ t[2][b as usize] ^ t[1][c as usize] ^ t[0][d as usize]
    }

    fn update(&self, mut state: u32, data: &[u8]) -> u32 {
        let t = &self.tables;
        let mut blocks = data.chunks_exact(8);
        for block in &mut blocks {
            let [a, b, c, d] = (state ^ le_u32(block, 0)).to_le_bytes();
            state = t[7][a as usize]
                ^ t[6][b as usize]
                ^ t[5][c as usize]
                ^ t[4][d as usize]
                ^ t[3][block[4] as usize]
                ^ t[2][block[5] as usize]
                ^ t[1][block[6] as usize]
                ^ t[0][block[7] as usize];
        }
        for &byte in blocks.remainder() {
            state = self.byte(state, byte);
        }
        state
    }

    /// Multiply two polynomials modulo the CRC polynomial.
    fn multiply(&self, a: u32, b: u32) -> u32 {
        let product = carryless_product(a, b) << 1;
        (product >> 32) as u32 ^ self.word(product as u32, 0)
    }
}

/// Multiply without carries. Each factor is split into four parts with three
/// zero bits between data bits, which leaves room for the ordinary carries.
fn carryless_product(a: u32, b: u32) -> u64 {
    const PARTS: [u32; 4] = [0x1111_1111, 0x2222_2222, 0x4444_4444, 0x8888_8888];
    let a = PARTS.map(|mask| u64::from(a & mask));
    let b = PARTS.map(|mask| u64::from(b & mask));
    let mut product = 0;
    for i in 0..4 {
        let mut sum = 0;
        for j in 0..4 {
            sum ^= a[j].wrapping_mul(b[(4 + i - j) & 3]);
        }
        product |= sum & (0x1111_1111_1111_1111 << i);
    }
    product
}

// ---- Records --------------------------------------------------------------

/// The payload of the valid record at `at`, if there is one.
fn valid_record<'a>(log: &'a [u8], at: usize, crc: &Crc) -> Option<&'a [u8]> {
    let header = log.get(at..at + RECORD_HEADER)?;
    let length = le_u32(header, 0);
    if length == 0 || length > MAX_PAYLOAD {
        return None;
    }
    let body = at + RECORD_HEADER;
    let payload = log.get(body..body + length as usize)?;
    let state = crc.update(crc.word(!0, length), payload);
    (!state == le_u32(header, 4)).then_some(payload)
}

/// Whether a valid record starts at any offset after `damaged`.
///
/// Checking each offset directly would cost up to 1 MiB of CRC work per byte of
/// a hostile tail. Instead, let P[i] be the CRC state, started from zero, at
/// offset i. Because CRCs are linear, the state after log[a..b] started from s
/// is P[b] ^ (P[a] ^ s) * x^(8(b-a)), which is one multiplication.
fn valid_record_after(log: &[u8], damaged: usize, crc: &Crc) -> bool {
    // A ring is enough: no record spans more than half of it.
    const RING: usize = 2 * MAX_PAYLOAD as usize;

    let mut power = 0x8000_0000u32; // x^0 in reflected form
    let powers: Vec<u32> = (0..=MAX_PAYLOAD)
        .map(|_| {
            let current = power;
            power = crc.byte(power, 0);
            current
        })
        .collect();

    let mut states = vec![0u32; RING];
    let mut state = 0;
    let mut ready = damaged;
    for start in damaged + 1..log.len().saturating_sub(RECORD_HEADER) {
        let length = le_u32(log, start);
        if length == 0 || length > MAX_PAYLOAD {
            continue;
        }
        let body = start + RECORD_HEADER;
        let end = body + length as usize;
        if end > log.len() {
            continue;
        }
        while ready < end {
            state = crc.byte(state, log[ready]);
            ready += 1;
            states[ready % RING] = state;
        }
        let seed = states[body % RING] ^ crc.word(!0, length);
        let computed = states[end % RING] ^ crc.multiply(seed, powers[length as usize]);
        if !computed == le_u32(log, start + 4) {
            return true;
        }
    }
    false
}

/// The key, and for a put the value, of a write; None if it is malformed.
fn parse_write(payload: &[u8]) -> Option<(&[u8], Option<&[u8]>)> {
    let rest = payload.get(PAYLOAD_HEADER..)?;
    let key_length = usize::from(u16::from_le_bytes([*rest.first()?, *rest.get(1)?]));
    let key = rest.get(2..2 + key_length)?;
    let rest = &rest[2 + key_length..];
    if payload[0] == DELETE {
        return rest.is_empty().then_some((key, None));
    }
    if rest.len() < 4 {
        return None;
    }
    let value = &rest[4..];
    (value.len() == le_u32(rest, 0) as usize).then_some((key, Some(value)))
}

/// Re-read a write that was validated when it was first seen.
fn write_at(log: &[u8], record: usize) -> (&[u8], Option<&[u8]>) {
    let body = record + RECORD_HEADER;
    let payload = &log[body..body + le_u32(log, record) as usize];
    parse_write(payload).unwrap_or((&[], None))
}

// ---- Replay ---------------------------------------------------------------

const NO_WRITE: u32 = u32::MAX;

/// Kept small, because a log can hold millions of transactions.
enum Transaction {
    /// Index of the latest write, or NO_WRITE.
    Open(u32),
    Closed,
}

struct PendingWrite {
    record: usize,
    /// Index of the transaction's write before this one, or NO_WRITE.
    previous: u32,
}

#[derive(Default)]
struct Replay {
    transactions: HashMap<u64, Transaction>,
    writes: Vec<PendingWrite>,
    /// Offsets of the committed writes, in the order in which they take effect.
    applied: Vec<usize>,
    commits: u64,
}

impl Replay {
    /// Apply one valid record; None means that its content is corrupt.
    fn apply(&mut self, record: usize, payload: &[u8]) -> Option<()> {
        let mut id = [0u8; 8];
        id.copy_from_slice(payload.get(1..PAYLOAD_HEADER)?);
        let id = u64::from_le_bytes(id);
        let kind = payload[0];

        match kind {
            PUT | DELETE => {
                parse_write(payload)?;
            }
            BEGIN | COMMIT | ABORT if payload.len() == PAYLOAD_HEADER => {}
            _ => return None,
        }
        if kind == BEGIN {
            let reused = self.transactions.insert(id, Transaction::Open(NO_WRITE)).is_some();
            return (!reused).then_some(());
        }

        let transaction = self.transactions.get_mut(&id)?;
        let Transaction::Open(last) = *transaction else {
            return None;
        };
        if kind == PUT || kind == DELETE {
            // A write takes at least 19 bytes of log, so indexes fit in 32 bits.
            *transaction = Transaction::Open(self.writes.len() as u32);
            self.writes.push(PendingWrite { record, previous: last });
            return Some(());
        }
        *transaction = Transaction::Closed;
        if kind == COMMIT {
            self.commits += 1;
            let first = self.applied.len();
            let mut next = last;
            while next != NO_WRITE {
                let write = &self.writes[next as usize];
                self.applied.push(write.record);
                next = write.previous;
            }
            self.applied[first..].reverse();
        }
        Some(())
    }
}

// ---- Final state ----------------------------------------------------------

struct Entry {
    chunk: u64,
    sequence: usize,
    record: usize,
}

const CHUNK_BYTES: usize = 7;
const MORE: u64 = 8;

/// Seven key bytes, then how many bytes were left there: 0 to 7, or MORE. This
/// orders like the keys themselves, also when one key is a prefix of another.
fn key_chunk(key: &[u8], depth: usize) -> u64 {
    let rest = &key[depth..];
    let size = rest.len().min(CHUNK_BYTES);
    let mut bytes = [0u8; 8];
    bytes[..size].copy_from_slice(&rest[..size]);
    bytes[7] = rest.len().min(MORE as usize) as u8;
    u64::from_be_bytes(bytes)
}

/// Sort by key, then by sequence. Working in chunks keeps the cost in line with
/// the size of the keys, even if they all share long prefixes.
fn sort_entries(log: &[u8], entries: &mut [Entry]) {
    let mut work = vec![(0, entries.len(), 0)];
    while let Some((start, end, depth)) = work.pop() {
        let group = &mut entries[start..end];
        for entry in group.iter_mut() {
            entry.chunk = key_chunk(write_at(log, entry.record).0, depth);
        }
        group.sort_unstable_by_key(|entry| (entry.chunk, entry.sequence));
        let mut first = 0;
        while first < group.len() {
            let chunk = group[first].chunk;
            let mut last = first + 1;
            while last < group.len() && group[last].chunk == chunk {
                last += 1;
            }
            if last - first > 1 && chunk & 255 == MORE {
                work.push((start + first, start + last, depth + CHUNK_BYTES));
            }
            first = last;
        }
    }
}

/// Offsets of the puts that survive, in key order.
fn surviving_puts(log: &[u8], applied: Vec<usize>) -> Vec<usize> {
    let mut entries: Vec<Entry> = applied
        .into_iter()
        .enumerate()
        .map(|(sequence, record)| Entry { chunk: 0, sequence, record })
        .collect();
    sort_entries(log, &mut entries);

    let mut puts = Vec::new();
    for (i, entry) in entries.iter().enumerate() {
        let (key, value) = write_at(log, entry.record);
        let overwritten = entries
            .get(i + 1)
            .map_or(false, |next| write_at(log, next.record).0 == key);
        if !overwritten && value.is_some() {
            puts.push(entry.record);
        }
    }
    puts
}

struct Recovered {
    end: usize,
    commits: u64,
    puts: Vec<usize>,
}

/// Recover the state, or return the offset of the first corruption.
fn recover(log: &[u8]) -> Result<Recovered, usize> {
    let crc = Crc::new();
    let mut replay = Replay::default();
    let mut at = 0;
    while let Some(payload) = valid_record(log, at, &crc) {
        replay.apply(at, payload).ok_or(at)?;
        at += RECORD_HEADER + payload.len();
    }
    if at < log.len() && valid_record_after(log, at, &crc) {
        return Err(at);
    }
    let Replay { applied, commits, .. } = replay; // frees the rest
    Ok(Recovered { end: at, commits, puts: surviving_puts(log, applied) })
}

fn push_hex(line: &mut Vec<u8>, bytes: &[u8]) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    line.reserve(2 * bytes.len() + 1);
    for &byte in bytes {
        line.extend_from_slice(&[DIGITS[(byte >> 4) as usize], DIGITS[(byte & 15) as usize]]);
    }
}

fn run() -> io::Result<()> {
    let mut log = Vec::new();
    io::stdin().lock().read_to_end(&mut log)?;

    let mut out = BufWriter::with_capacity(1 << 16, io::stdout().lock());
    match recover(&log) {
        Err(offset) => writeln!(out, "CORRUPT {offset}")?,
        Ok(state) => {
            writeln!(out, "OK {} {} {}", state.end, state.commits, state.puts.len())?;
            let mut line = Vec::new();
            for record in state.puts {
                let (key, value) = write_at(&log, record);
                line.clear();
                push_hex(&mut line, key);
                line.push(b' ');
                push_hex(&mut line, value.unwrap_or_default());
                line.push(b'\n');
                out.write_all(&line)?;
            }
        }
    }
    out.flush()
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}
<<<END>>>

<<<FILE TransferEngine.java>>>
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.LongAdder;
import java.util.concurrent.locks.Condition;
import java.util.concurrent.locks.ReentrantLock;

/**
 * An in-memory transfer engine with idempotency keys and a write-ahead journal.
 *
 * <p>One lock, {@code state}, guards everything that changes. It is held only for
 * short bookkeeping, never during a journal call. A transfer instead reserves both
 * of its accounts at once by marking them busy. Since nobody waits while holding
 * a reservation, transfers cannot deadlock, and a slow journal call delays only
 * transfers that use the same accounts. There is no {@code synchronized}, so
 * blocked virtual threads release their carriers.
 */
public final class TransferEngine {
    public enum Status { OK, INSUFFICIENT, UNKNOWN_ACCOUNT, INVALID, CONFLICT }

    public record Result(Status status, long txId) {}

    public record Stats(long ok, long rejected, long replayed) {}

    public interface Journal {
        void append(long txId, String key, String from, String to, long amount) throws IOException;
    }

    private static final int MAX_KEY_LENGTH = 128;

    private static final class Account {
        final Condition freed;
        long balance;
        boolean busy;

        Account(long balance, Condition freed) {
            this.balance = balance;
            this.freed = freed;
        }
    }

    /** What is known about one idempotency key: a running call or its result. */
    private static final class Entry {
        final Account source;
        final Account target;
        final long amount;
        boolean running = true;
        Result result;
        int waiters;
        Condition changed; // created by the first waiter

        Entry(Account source, Account target, long amount) {
            this.source = source;
            this.target = target;
            this.amount = amount;
        }

        boolean matches(Account source, Account target, long amount) {
            return this.source == source && this.target == target && this.amount == amount;
        }
    }

    private final Journal journal;
    private final int maxKeys;
    private final Map<String, Account> accounts = new HashMap<>(); // never changes after construction

    private final ReentrantLock state = new ReentrantLock();
    private final Map<String, Entry> entries = new HashMap<>();
    private final ArrayDeque<String> completedKeys = new ArrayDeque<>(); // oldest first
    private long lastTxId;

    private final LongAdder ok = new LongAdder();
    private final LongAdder rejected = new LongAdder();
    private final LongAdder replayed = new LongAdder();

    public TransferEngine(Map<String, Long> opening, Journal journal, int maxKeys) {
        if (journal == null) {
            throw new NullPointerException("journal");
        }
        if (maxKeys < 0) {
            throw new IllegalArgumentException("maxKeys must not be negative");
        }
        this.journal = journal;
        this.maxKeys = maxKeys;
        opening.forEach((name, balance) -> {
            if (name == null || balance == null || balance < 0) {
                throw new IllegalArgumentException("accounts need a name and a balance of at least 0");
            }
            accounts.put(name, new Account(balance, state.newCondition()));
        });
    }

    public Result transfer(String key, String from, String to, long amount)
            throws IOException, InterruptedException {
        if (key == null || key.length() > MAX_KEY_LENGTH || key.isBlank()
                || from == null || to == null || from.equals(to) || amount <= 0) {
            return new Result(Status.INVALID, 0);
        }
        Account source = accounts.get(from);
        Account target = accounts.get(to);
        if (source == null || target == null) {
            return new Result(Status.UNKNOWN_ACCOUNT, 0);
        }

        Entry entry;
        Result success;
        state.lockInterruptibly();
        try {
            entry = entries.get(key);
            if (entry == null) {
                entry = new Entry(source, target, amount);
                entries.put(key, entry);
            } else if (!entry.matches(source, target, amount)) {
                return new Result(Status.CONFLICT, 0);
            } else {
                Result known = awaitResult(key, entry);
                if (known != null) {
                    replayed.increment();
                    return known;
                }
                entry.running = true; // the earlier call failed, so this one takes over
            }

            try {
                awaitFree(source, target);
            } catch (InterruptedException e) {
                abandon(key, entry);
                throw e;
            }
            Status refusal = refusal(source, target, amount);
            if (refusal != null) {
                Result result = new Result(refusal, 0);
                release(source, target); // pass on the wake-up that this call may have used
                complete(key, entry, result);
                return result;
            }
            success = new Result(Status.OK, ++lastTxId);
            source.busy = true;
            target.busy = true;
        } finally {
            state.unlock();
        }

        boolean journaled = false;
        try {
            journal.append(success.txId(), key, from, to, amount);
            journaled = true;
        } finally {
            // Not interruptible: once journaled, the transfer has to be applied.
            state.lock();
            try {
                if (journaled) {
                    source.balance -= amount;
                    target.balance += amount;
                }
                release(source, target);
                if (journaled) {
                    complete(key, entry, success);
                } else {
                    abandon(key, entry);
                }
            } finally {
                state.unlock();
            }
        }
        return success;
    }

    /** Returns all balances as of one moment. */
    public Map<String, Long> snapshot() throws InterruptedException {
        state.lockInterruptibly();
        try {
            Map<String, Long> balances = HashMap.newHashMap(accounts.size());
            accounts.forEach((name, account) -> balances.put(name, account.balance));
            return balances;
        } finally {
            state.unlock();
        }
    }

    /** Takes no lock, so polling never slows transfers. */
    public Stats stats() {
        return new Stats(ok.sum(), rejected.sum(), replayed.sum());
    }

    // Everything below requires the state lock.

    private static Status refusal(Account source, Account target, long amount) {
        if (source.balance < amount) {
            return Status.INSUFFICIENT;
        }
        return target.balance > Long.MAX_VALUE - amount ? Status.INVALID : null;
    }

    /** Waits for the running call. Returns null if it failed and the caller should take over. */
    private Result awaitResult(String key, Entry entry) throws InterruptedException {
        if (entry.running) {
            if (entry.changed == null) {
                entry.changed = state.newCondition();
            }
            entry.waiters++;
            try {
                while (entry.running) {
                    entry.changed.await();
                }
            } catch (InterruptedException e) {
                entry.waiters--;
                if (!entry.running && entry.result == null) {
                    abandon(key, entry); // offer the takeover to somebody else
                }
                throw e;
            }
            entry.waiters--;
        }
        return entry.result;
    }

    /** Gives up a key without a result: one waiter takes over, or the key is forgotten. */
    private void abandon(String key, Entry entry) {
        entry.running = false;
        if (entry.waiters > 0) {
            entry.changed.signal();
        } else {
            entries.remove(key);
        }
    }

    private void complete(String key, Entry entry, Result result) {
        entry.result = result;
        entry.running = false;
        if (entry.waiters > 0) {
            entry.changed.signalAll();
        }
        if (result.status() == Status.INVALID) {
            entries.remove(key); // answered to the waiters, but not remembered
            return;
        }
        (result.status() == Status.OK ? ok : rejected).increment();
        completedKeys.addLast(key);
        if (completedKeys.size() > maxKeys) {
            entries.remove(completedKeys.removeFirst());
        }
    }

    /**
     * Waits until both accounts are free. Each release wakes one waiter per account.
     * A waiter that cannot use its wake-up, because its other account is busy, passes
     * it on before it waits there.
     */
    private static void awaitFree(Account source, Account target) throws InterruptedException {
        while (source.busy || target.busy) {
            Account blocker = source.busy ? source : target;
            Account other = source.busy ? target : source;
            if (!other.busy) {
                other.freed.signal();
            }
            blocker.freed.await();
        }
    }

    private static void release(Account source, Account target) {
        source.busy = false;
        target.busy = false;
        source.freed.signal();
        target.freed.signal();
    }
}
<<<END>>>

<<<FILE webhook.go>>>
// Package webhook delivers signed webhooks to URLs that customers control,
// without letting those URLs reach internal systems.
//
// It speaks HTTP/1.1 over its own connections instead of using http.Transport.
// Each attempt dials exactly the addresses it has just checked, and everything
// it starts has ended by the time it returns.
package webhook

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"errors"
	"io"
	"math"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"
)

var (
	ErrInvalidURL = errors.New("webhook: invalid URL")
	ErrBlocked    = errors.New("webhook: destination address is not allowed")
	ErrTooLarge   = errors.New("webhook: response body is too large")
)

// maxHeaderBytes bounds everything a server may send before the response body.
const maxHeaderBytes = 256 << 10

// backoff holds the waits between attempts, and so sets their number.
var backoff = [...]time.Duration{100 * time.Millisecond, 200 * time.Millisecond}

type Config struct {
	Resolve func(ctx context.Context, host string) ([]netip.Addr, error)
	Dial    func(ctx context.Context, network, address string) (net.Conn, error)
	Now     func() time.Time
	Logf    func(format string, args ...any)
	RootCAs *x509.CertPool
	Timeout time.Duration // per attempt, including reading the response
	MaxBody int64         // largest response body accepted, in bytes
	PerHost int           // concurrent deliveries per host name, ignoring case
}

type Result struct {
	Status int
	Body   []byte
}

// Client delivers webhooks. It is safe for concurrent use.
type Client struct {
	cfg   Config
	mu    sync.Mutex
	hosts map[string]*hostSlots // only hosts with a running or waiting delivery
}

type hostSlots struct {
	slots chan struct{}
	users int // guarded by Client.mu
}

// New rejects nil functions and non-positive limits. RootCAs may be nil.
func New(cfg Config) (*Client, error) {
	if cfg.Resolve == nil || cfg.Dial == nil || cfg.Now == nil || cfg.Logf == nil {
		return nil, errors.New("webhook: Resolve, Dial, Now and Logf are required")
	}
	if cfg.Timeout <= 0 || cfg.MaxBody <= 0 || cfg.PerHost <= 0 {
		return nil, errors.New("webhook: Timeout, MaxBody and PerHost must be positive")
	}
	return &Client{cfg: cfg, hosts: make(map[string]*hostSlots)}, nil
}

// deliveryError has a fixed message. Its cause can be matched with errors.Is but
// is never printed, since a server can echo the request into a protocol error.
type deliveryError struct {
	message string
	cause   error
	retry   bool
}

func (e *deliveryError) Error() string        { return "webhook: " + e.message }
func (e *deliveryError) Is(target error) bool { return errors.Is(e.cause, target) }

func networkError(ctx context.Context, message string, cause error) error {
	return &deliveryError{message: message, cause: errors.Join(ctx.Err(), cause), retry: true}
}

// Deliver posts body to rawURL and returns the final response, whatever its status.
func (c *Client) Deliver(ctx context.Context, rawURL string, secret, body []byte) (Result, error) {
	dest, err := parseDestination(rawURL)
	if err != nil {
		return Result{}, err
	}
	release, err := c.acquire(ctx, dest.slotKey())
	if err != nil {
		return Result{}, err
	}
	defer release()

	result, attempts, err := c.deliver(ctx, dest, secret, body)
	// Never log the path, query, signature or body: they are secrets.
	if err != nil {
		c.cfg.Logf("webhook: delivery failed: host=%s attempts=%d request_bytes=%d error=%q",
			dest.host, attempts, len(body), err.Error())
	} else if result.Status < 200 || result.Status > 299 {
		c.cfg.Logf("webhook: delivery refused: host=%s attempts=%d request_bytes=%d status=%d",
			dest.host, attempts, len(body), result.Status)
	}
	return result, err
}

func (c *Client) deliver(ctx context.Context, dest destination, secret, body []byte) (Result, int, error) {
	for attempt := 0; ; attempt++ {
		result, err := c.attempt(ctx, dest, secret, body, attempt)
		if err != nil && ctx.Err() != nil {
			return Result{}, attempt + 1, cancelled(ctx)
		}
		if attempt == len(backoff) || !shouldRetry(result, err) {
			return result, attempt + 1, err
		}
		timer := time.NewTimer(backoff[attempt])
		select {
		case <-timer.C:
		case <-ctx.Done():
			timer.Stop()
			return Result{}, attempt + 1, cancelled(ctx)
		}
	}
}

func cancelled(ctx context.Context) error {
	return &deliveryError{message: "delivery cancelled", cause: ctx.Err()}
}

func shouldRetry(result Result, err error) bool {
	if err != nil {
		var failure *deliveryError
		return errors.As(err, &failure) && failure.retry
	}
	switch result.Status {
	case http.StatusBadGateway, http.StatusServiceUnavailable, http.StatusGatewayTimeout:
		return true
	}
	return false
}

// acquire waits for one of the host's delivery slots.
func (c *Client) acquire(ctx context.Context, host string) (release func(), err error) {
	if ctx.Err() != nil {
		return nil, cancelled(ctx)
	}
	c.mu.Lock()
	entry := c.hosts[host]
	if entry == nil {
		entry = &hostSlots{slots: make(chan struct{}, c.cfg.PerHost)}
		c.hosts[host] = entry
	}
	entry.users++
	c.mu.Unlock()

	leave := func() {
		c.mu.Lock()
		defer c.mu.Unlock()
		entry.users--
		if entry.users == 0 {
			delete(c.hosts, host)
		}
	}
	select {
	case entry.slots <- struct{}{}:
		return func() { <-entry.slots; leave() }, nil
	case <-ctx.Done():
		leave()
		return nil, cancelled(ctx)
	}
}

type destination struct {
	url     *url.URL
	host    string
	port    uint16
	literal netip.Addr // valid if host is an IP address
}

func parseDestination(rawURL string) (destination, error) {
	u, err := url.Parse(rawURL)
	if err != nil || u.Scheme != "https" || u.User != nil || u.Opaque != "" {
		return destination{}, ErrInvalidURL
	}
	dest := destination{url: u, host: u.Hostname()}
	switch u.Port() {
	case "", "443":
		dest.port = 443
	case "8443":
		dest.port = 8443
	default:
		return destination{}, ErrInvalidURL
	}
	literal, err := netip.ParseAddr(dest.host)
	if err == nil {
		dest.literal = literal
	}
	bracketed := strings.HasPrefix(u.Host, "[")
	if bracketed != dest.literal.Is6() || (!bracketed && !validHostName(dest.host)) {
		return destination{}, ErrInvalidURL
	}
	return dest, nil
}

// validHostName accepts ASCII names only; international names must be punycode.
func validHostName(host string) bool {
	if host == "" || len(host) > 254 {
		return false
	}
	for _, r := range host {
		switch {
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9':
		case r == '-', r == '.', r == '_':
		default:
			return false
		}
	}
	return true
}

// slotKey gives every spelling of the same host the same slots.
func (d destination) slotKey() string {
	if d.literal.IsValid() {
		return d.literal.Unmap().String()
	}
	return strings.ToLower(strings.TrimSuffix(d.host, "."))
}

func prefixes(cidrs ...string) []netip.Prefix {
	list := make([]netip.Prefix, len(cidrs))
	for i, cidr := range cidrs {
		list[i] = netip.MustParsePrefix(cidr)
	}
	return list
}

var (
	globalIPv6 = netip.MustParsePrefix("2000::/3")
	notPublic  = prefixes(
		"0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
		"172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15",
		"198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3",
		"2001::/23", "2001:db8::/32", "2002::/16",
	)
)

func isPublic(addr netip.Addr) bool {
	if !addr.IsValid() || addr.Zone() != "" {
		return false
	}
	addr = addr.Unmap()
	if addr.Is6() && !globalIPv6.Contains(addr) {
		return false
	}
	for _, prefix := range notPublic {
		if prefix.Contains(addr) {
			return false
		}
	}
	return true
}

// resolve returns the destination's addresses, all of them checked.
func (c *Client) resolve(ctx context.Context, dest destination) ([]netip.Addr, error) {
	addrs := []netip.Addr{dest.literal}
	if !dest.literal.IsValid() {
		var err error
		if addrs, err = c.cfg.Resolve(ctx, dest.host); err != nil {
			return nil, networkError(ctx, "host lookup failed", err)
		}
	}
	if len(addrs) == 0 {
		return nil, ErrBlocked
	}
	for _, addr := range addrs {
		if !isPublic(addr) {
			return nil, ErrBlocked
		}
	}
	return addrs, nil
}

// connect tries the addresses in turn. Each attempt starts with another one, so
// that a single unresponsive address cannot use up every attempt.
func (c *Client) connect(ctx context.Context, addrs []netip.Addr, port uint16, attempt int) (net.Conn, error) {
	var lastErr error
	for i := range addrs {
		addr := addrs[(attempt+i)%len(addrs)].Unmap()
		conn, err := c.cfg.Dial(ctx, "tcp", netip.AddrPortFrom(addr, port).String())
		if err == nil {
			return conn, nil
		}
		lastErr = err
		if ctx.Err() != nil {
			break
		}
	}
	return nil, networkError(ctx, "connection failed", lastErr)
}

func (c *Client) attempt(ctx context.Context, dest destination, secret, body []byte, attempt int) (Result, error) {
	ctx, cancel := context.WithTimeout(ctx, c.cfg.Timeout)
	defer cancel()

	addrs, err := c.resolve(ctx, dest)
	if err != nil {
		return Result{}, err
	}
	raw, err := c.connect(ctx, addrs, dest.port, attempt)
	if err != nil {
		return Result{}, err
	}
	// Close the raw connection rather than the TLS one, whose Close may block.
	defer raw.Close()
	stop := context.AfterFunc(ctx, func() { raw.Close() })
	defer stop()

	conn := tls.Client(raw, &tls.Config{
		RootCAs:    c.cfg.RootCAs,
		ServerName: dest.host,
		MinVersion: tls.VersionTLS12,
		NextProtos: []string{"http/1.1"},
	})
	if err := conn.HandshakeContext(ctx); err != nil {
		var certificate *tls.CertificateVerificationError
		if errors.As(err, &certificate) {
			return Result{}, &deliveryError{message: "certificate verification failed", cause: err}
		}
		return Result{}, networkError(ctx, "TLS handshake failed", err)
	}

	req, err := c.newRequest(ctx, dest, secret, body)
	if err != nil {
		return Result{}, err
	}
	// Write in the background: a server may answer before it has read everything.
	written := make(chan struct{})
	go func() {
		defer close(written)
		_ = req.Write(conn) // if this fails, reading the response fails too
	}()
	defer func() {
		raw.Close()
		<-written
	}()
	return c.readResponse(ctx, conn, req)
}

func (c *Client) newRequest(ctx context.Context, dest destination, secret, body []byte) (*http.Request, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, dest.url.String(), bytes.NewReader(body))
	if err != nil {
		return nil, ErrInvalidURL
	}
	timestamp := strconv.FormatInt(c.cfg.Now().Unix(), 10)
	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte(timestamp + "."))
	mac.Write(body)

	req.Close = true
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("User-Agent", "Meridian-Webhook/1.0")
	req.Header.Set("Accept-Encoding", "identity")
	req.Header.Set("X-Meridian-Signature", "t="+timestamp+",v1="+hex.EncodeToString(mac.Sum(nil)))
	return req, nil
}

func (c *Client) readResponse(ctx context.Context, conn io.Reader, req *http.Request) (Result, error) {
	limited := &io.LimitedReader{R: conn, N: maxHeaderBytes}
	reader := bufio.NewReader(limited)
	var resp *http.Response
	for {
		var err error
		if resp, err = http.ReadResponse(reader, req); err != nil {
			return Result{}, networkError(ctx, "reading the response failed", err)
		}
		informational := resp.StatusCode >= 100 && resp.StatusCode <= 199
		if !informational || resp.StatusCode == http.StatusSwitchingProtocols {
			break
		}
	}
	limited.N = math.MaxInt64 // from here on, MaxBody is the limit

	// The body is not closed, because that could wait for the server to send the
	// rest of it. The caller closes the connection.
	var content io.Reader = resp.Body
	if strings.EqualFold(resp.Header.Get("Content-Encoding"), "gzip") {
		unzipped, err := gzip.NewReader(resp.Body)
		switch {
		case err == nil:
			content = unzipped
		case errors.Is(err, io.EOF): // no body at all
			content = http.NoBody
		default:
			return Result{}, networkError(ctx, "reading the response failed", err)
		}
	}
	limit := c.cfg.MaxBody
	if limit < math.MaxInt64 {
		limit++
	}
	data, err := io.ReadAll(io.LimitReader(content, limit))
	if int64(len(data)) > c.cfg.MaxBody {
		return Result{}, ErrTooLarge
	}
	if err != nil {
		return Result{}, networkError(ctx, "reading the response failed", err)
	}
	return Result{Status: resp.StatusCode, Body: data}, nil
}
<<<END>>>

<<<FILE schema.ts>>>
// Validation library whose static types match its runtime behavior.
//
// A schema returns the parsed value, or `undefined` after reporting an issue.
// No schema accepts `undefined`, so the two cannot be confused.

const MAX_ISSUES = 100;
const MAX_DEPTH = 500;
const MAX_BIGINT_LENGTH = 40;
const BIGINT_PATTERN = /^(?:0|-?[1-9][0-9]*)$/;

export type IssueCode = "type" | "range" | "missing" | "unknown_key" | "tag" | "depth";
export type Issue = { path: string; code: IssueCode };

export interface Schema<out T> {
  readonly validate: (input: unknown, at: Cursor) => T | undefined;
}

type JsonObject = Readonly<Record<string, unknown>>;
type Member = [key: string, value: unknown];

interface ObjectSchema<out T> extends Schema<T> {
  readonly declaredKeys: ReadonlySet<string>;
  /** Checks the members of an object, ignoring `tagKey` if it is given. */
  readonly readMembers: (input: JsonObject, at: Cursor, tagKey?: string) => Member[] | undefined;
}

interface Optional<out T> {
  readonly optional: Schema<T>;
}

type Shape = Readonly<Record<string, Schema<unknown> | Optional<unknown>>>;
type Variants = Readonly<Record<string, ObjectSchema<object>>>;

export type Infer<S> = S extends Schema<infer T> ? T : never;

type Flatten<T> = { [K in keyof T]: T[K] };

type OptionalKeys<S> = {
  [K in keyof S]: S[K] extends Optional<unknown> ? K : never;
}[keyof S];

type InferShape<S> = Flatten<
  { [K in Exclude<keyof S, OptionalKeys<S>>]: S[K] extends Schema<infer T> ? T : never } & {
    [K in OptionalKeys<S>]?: S[K] extends Optional<infer T> ? T : never;
  }
>;

type InferTagged<Key extends string, V> = {
  [Tag in keyof V]: V[Tag] extends ObjectSchema<infer T>
    ? Flatten<{ [K in Key]: `${Tag & (string | number)}` } & T>
    : never;
}[keyof V];

type Limits = { readonly min?: number; readonly max?: number };

/** A position in the input. Its path is only built when an issue needs it. */
class Cursor {
  readonly depth: number;
  readonly #issues: Issue[];
  readonly #parent: Cursor | undefined;
  readonly #key: string | number;
  #path: string | undefined;

  constructor(issues: Issue[], parent?: Cursor, key: string | number = "") {
    this.#issues = issues;
    this.#parent = parent;
    this.#key = key;
    this.depth = parent === undefined ? 0 : parent.depth + 1;
  }

  child(key: string | number): Cursor {
    return new Cursor(this.#issues, this, key);
  }

  /** True once the issue limit is reached and all work should stop. */
  get full(): boolean {
    return this.#issues.length >= MAX_ISSUES;
  }

  fail(code: IssueCode): undefined {
    if (!this.full) {
      this.#issues.push({ path: this.#pointer(), code });
    }
    return undefined;
  }

  #pointer(): string {
    if (this.#path === undefined) {
      const key = String(this.#key).replaceAll("~", "~0").replaceAll("/", "~1");
      this.#path = this.#parent === undefined ? "" : `${this.#parent.#pointer()}/${key}`;
    }
    return this.#path;
  }
}

function visit<T>(schema: Schema<T>, input: unknown, at: Cursor): T | undefined {
  return at.depth > MAX_DEPTH ? at.fail("depth") : schema.validate(input, at);
}

function isObject(input: unknown): input is JsonObject {
  return typeof input === "object" && input !== null && !Array.isArray(input);
}

function within(size: number, { min = -Infinity, max = Infinity }: Limits): boolean {
  return size >= min && size <= max;
}

function countCodePoints(text: string): number {
  let count = 0;
  for (let i = 0; i < text.length; i++) {
    if ((text.codePointAt(i) ?? 0) > 0xffff) {
      i++;
    }
    count++;
  }
  return count;
}

function buildObject<T>(members: readonly Member[]): T {
  // fromEntries defines own data properties, so "__proto__" is an ordinary key.
  const built: unknown = Object.fromEntries(members);
  // Sound: callers pass one member per declared key that is present, each with a
  // value that its own schema returned, and T is derived from the same schemas.
  return built as T;
}

function object<const S extends Shape>(shape: S): ObjectSchema<InferShape<S>> {
  const fields = Object.entries<Schema<unknown> | Optional<unknown>>(shape).map(([key, field]) =>
    "optional" in field
      ? { key, schema: field.optional, required: false }
      : { key, schema: field, required: true },
  );
  const declaredKeys: ReadonlySet<string> = new Set(fields.map((field) => field.key));

  const readMembers = (input: JsonObject, at: Cursor, tagKey?: string): Member[] | undefined => {
    const members: Member[] = [];
    let valid = true;
    for (const { key, schema, required } of fields) {
      if (at.full) {
        return undefined;
      }
      if (Object.hasOwn(input, key)) {
        const value = visit(schema, input[key], at.child(key));
        if (value === undefined) {
          valid = false;
        } else {
          members.push([key, value]);
        }
      } else if (required) {
        at.child(key).fail("missing");
        valid = false;
      }
    }
    for (const key of Object.keys(input)) {
      if (at.full) {
        return undefined;
      }
      if (!declaredKeys.has(key) && key !== tagKey) {
        at.child(key).fail("unknown_key");
        valid = false;
      }
    }
    return valid ? members : undefined;
  };

  return {
    declaredKeys,
    readMembers,
    validate: (input, at) => {
      if (!isObject(input)) {
        return at.fail("type");
      }
      const members = readMembers(input, at);
      return members === undefined ? undefined : buildObject<InferShape<S>>(members);
    },
  };
}

function tagged<const Key extends string, const V extends Variants>(
  key: Key,
  variants: V,
): Schema<InferTagged<Key, V>> {
  const byTag = new Map(Object.entries<ObjectSchema<object>>(variants));
  for (const variant of byTag.values()) {
    if (variant.declaredKeys.has(key)) {
      throw new TypeError("a variant must not declare the tag key itself");
    }
  }
  return {
    validate: (input, at) => {
      if (!isObject(input)) {
        return at.fail("type");
      }
      const tagAt = at.child(key);
      if (!Object.hasOwn(input, key)) {
        return tagAt.fail("tag");
      }
      if (tagAt.depth > MAX_DEPTH) {
        return tagAt.fail("depth");
      }
      const tag = input[key];
      const variant = typeof tag === "string" ? byTag.get(tag) : undefined;
      if (variant === undefined) {
        return tagAt.fail("tag");
      }
      const members = variant.readMembers(input, at, key);
      return members === undefined
        ? undefined
        : buildObject<InferTagged<Key, V>>([[key, tag], ...members]);
    },
  };
}

export const s = {
  /** A string. The limits count Unicode code points. */
  string(limits: Limits = {}): Schema<string> {
    return {
      validate: (input, at) => {
        if (typeof input !== "string") {
          return at.fail("type");
        }
        return within(countCodePoints(input), limits) ? input : at.fail("range");
      },
    };
  },

  /** A safe integer. */
  int(limits: Limits = {}): Schema<number> {
    return {
      validate: (input, at) => {
        if (typeof input !== "number" || !Number.isSafeInteger(input)) {
          return at.fail("type");
        }
        return within(input, limits) ? input : at.fail("range");
      },
    };
  },

  /** A decimal string, parsed into a bigint. */
  bigint(): Schema<bigint> {
    return {
      validate: (input, at) =>
        typeof input === "string" &&
        input.length <= MAX_BIGINT_LENGTH &&
        BIGINT_PATTERN.test(input)
          ? BigInt(input)
          : at.fail("type"),
    };
  },

  /** Exactly one string, number or boolean. */
  literal<const T extends string | number | boolean>(expected: T): Schema<T> {
    return { validate: (input, at) => (input === expected ? expected : at.fail("type")) };
  },

  array<T>(element: Schema<T>, { max }: { readonly max: number }): Schema<T[]> {
    return {
      validate: (input, at) => {
        if (!Array.isArray(input)) {
          return at.fail("type");
        }
        const items: readonly unknown[] = input;
        if (items.length > max) {
          return at.fail("range");
        }
        const output: T[] = [];
        for (let i = 0; i < items.length; i++) {
          if (at.full) {
            return undefined;
          }
          const value = visit(element, items[i], at.child(i));
          if (value !== undefined) {
            output.push(value);
          }
        }
        return output.length === items.length ? output : undefined;
      },
    };
  },

  /** An object with exactly the declared keys. */
  object,

  /** Marks an object key that may be absent. */
  optional<T>(schema: Schema<T>): Optional<T> {
    return { optional: schema };
  },

  /** An object whose `key` member selects the variant. */
  tagged,

  /** Defers building a schema, for recursive types. */
  lazy<T>(build: () => Schema<T>): Schema<T> {
    let built: Schema<T> | undefined;
    return { validate: (input, at) => (built ??= build()).validate(input, at) };
  },
};

export function parse<T>(
  schema: Schema<T>,
  input: unknown,
): { ok: true; value: T } | { ok: false; issues: Issue[] } {
  const issues: Issue[] = [];
  const value = visit(schema, input, new Cursor(issues));
  return value === undefined ? { ok: false, issues } : { ok: true, value };
}
<<<END>>>

<<<FILE canon.mjs>>>
// Canonicalize JSON documents, one per line, and hash them.
//
// The parser is iterative and writes canonical text straight into the output
// buffer, with object members still in input order. Objects whose keys were not
// in order are noted, and one final pass moves their members into place. Sorting
// at the end, and not once per object, keeps deeply nested objects linear.
import { isUtf8 } from "node:buffer";
import { hash } from "node:crypto";

const OUTPUT_CHUNK = 1 << 20;
const HASH_LENGTH = 64;
const MAX_EXPONENT = 1_000_000;
const HUGE_EXPONENT = 1e15; // stands in for anything larger; no line can offset it

const NEWLINE = 0x0a;
const QUOTE = 0x22;
const COMMA = 0x2c;
const MINUS = 0x2d;
const DOT = 0x2e;
const ZERO = 0x30;
const COLON = 0x3a;
const BACKSLASH = 0x5c;
const OPEN_ARRAY = 0x5b;
const CLOSE_ARRAY = 0x5d;
const OPEN_OBJECT = 0x7b;
const CLOSE_OBJECT = 0x7d;
const LOWER_E = 0x65;
const LOWER_U = 0x75;

const SYNTAX = "SYNTAX";
const DUP = "DUP";
const SURROGATE = "SURROGATE";
const NUMBER = "NUMBER";

const ARRAY = -1; // marks an array on the container stack

// Character after a backslash -> code it stands for; 0 means invalid.
const SIMPLE_ESCAPES = new Uint8Array(256);
for (const [name, code] of ['""', "\\\\", "//", "b\b", "f\f", "n\n", "r\r", "t\t"]) {
  SIMPLE_ESCAPES[name.charCodeAt(0)] = code.charCodeAt(0);
}

// Code below 128 -> canonical escape, for the codes that need one.
const CANONICAL_ESCAPES = new Array(128).fill(null);
for (let code = 0; code < 0x20; code++) {
  CANONICAL_ESCAPES[code] = Buffer.from(`\\u${code.toString(16).padStart(4, "0")}`);
}
for (const name of '"\\bfnrt') {
  CANONICAL_ESCAPES[SIMPLE_ESCAPES[name.charCodeAt(0)]] = Buffer.from(`\\${name}`);
}

const HEX_VALUES = new Int8Array(256).fill(-1);
for (let value = 0; value < 16; value++) {
  const digit = value.toString(16);
  HEX_VALUES[digit.charCodeAt(0)] = value;
  HEX_VALUES[digit.toUpperCase().charCodeAt(0)] = value;
}

const LITERALS = new Map(["true", "false", "null"].map((s) => [s.charCodeAt(0), Buffer.from(s)]));

const isDigit = (c) => c >= 0x30 && c <= 0x39;

/** Copy from[start..end) to `to` at `at`; return the position after it. */
function copy(from, start, end, to, at) {
  if (end - start > 64) {
    to.set(from.subarray(start, end), at);
    return at + end - start;
  }
  while (start < end) to[at++] = from[start++];
  return at;
}

function writeUtf8(to, at, code) {
  if (code < 0x80) {
    to[at++] = code;
  } else if (code < 0x800) {
    to[at++] = 0xc0 | (code >> 6);
    to[at++] = 0x80 | (code & 63);
  } else if (code < 0x10000) {
    to[at++] = 0xe0 | (code >> 12);
    to[at++] = 0x80 | ((code >> 6) & 63);
    to[at++] = 0x80 | (code & 63);
  } else {
    to[at++] = 0xf0 | (code >> 18);
    to[at++] = 0x80 | ((code >> 12) & 63);
    to[at++] = 0x80 | ((code >> 6) & 63);
    to[at++] = 0x80 | (code & 63);
  }
  return at;
}

/**
 * The members of all open objects, as a stack. Keys are kept unescaped in UTF-8,
 * and start/end locate each member's text in the output.
 */
class MemberStack {
  constructor(lineLength) {
    const members = (lineLength >> 2) + 2; // a member takes at least 4 bytes: {"":
    this.keyBytes = new Uint8Array(lineLength + 1);
    this.keyTop = 0;
    this.top = 0;
    this.keyStart = new Int32Array(members);
    this.keyEnd = new Int32Array(members);
    this.start = new Int32Array(members);
    this.end = new Int32Array(members);
    this.order = new Int32Array(members); // result of sort()
    this.slots = new BigUint64Array(members);
    this.words = new Uint32Array(this.slots.buffer);
  }

  clear() {
    this.top = 0;
    this.keyTop = 0;
  }

  /** Drop all members from `base` on. */
  truncate(base) {
    if (base < this.top) this.keyTop = this.keyStart[base];
    this.top = base;
  }

  /** Compare two keys byte by byte, given that their first `skip` bytes are equal. */
  compare(a, b, skip) {
    const { keyBytes, keyStart, keyEnd } = this;
    let i = keyStart[a] + skip;
    let j = keyStart[b] + skip;
    const endA = keyEnd[a];
    const endB = keyEnd[b];
    while (i < endA && j < endB) {
      const difference = keyBytes[i++] - keyBytes[j++];
      if (difference !== 0) return difference;
    }
    return endA - i - (endB - j);
  }

  isAscending(base, top) {
    for (let i = base + 1; i < top; i++) {
      if (this.compare(i - 1, i, 0) >= 0) return false;
    }
    return true;
  }

  /**
   * Put the members base..top into `order`, sorted by key. Returns false if two
   * keys are equal.
   *
   * Large groups are sorted four key bytes at a time, packed into 64-bit integers
   * for the native sort: 32 bits of key, 3 bits for how many key bytes were left
   * (5 means more than 4), and 29 bits of member index.
   */
  sort(base, top) {
    const { keyBytes, keyStart, keyEnd, order, slots, words } = this;
    for (let i = base; i < top; i++) order[i - base] = i;
    const work = [0, top - base, 0];
    while (work.length > 0) {
      const depth = work.pop();
      const high = work.pop();
      const low = work.pop();
      if (high - low <= 16) {
        if (!this.insertionSort(low, high, depth)) return false;
        continue;
      }
      for (let i = low; i < high; i++) {
        const member = order[i];
        const at = keyStart[member] + depth;
        const left = keyEnd[member] - at;
        let prefix = 0;
        for (let k = 0; k < 4; k++) prefix = (prefix << 8) | (k < left ? keyBytes[at + k] : 0);
        words[2 * i] = (Math.min(left, 5) << 29) | (member - base);
        words[2 * i + 1] = prefix;
      }
      slots.subarray(low, high).sort();
      let first = low;
      for (let i = low; i < high; i++) {
        const left = words[2 * i] >>> 29;
        order[i] = base + (words[2 * i] & 0x1fffffff);
        const sameAsNext =
          i + 1 < high &&
          words[2 * i + 3] === words[2 * i + 1] &&
          words[2 * i + 2] >>> 29 === left;
        if (sameAsNext) continue;
        if (i > first) {
          if (left < 5) return false;
          work.push(first, i + 1, depth + 4);
        }
        first = i + 1;
      }
    }
    return true;
  }

  insertionSort(low, high, depth) {
    const { order } = this;
    for (let i = low + 1; i < high; i++) {
      const member = order[i];
      let j = i;
      for (; j > low; j--) {
        const difference = this.compare(order[j - 1], member, depth);
        if (difference === 0) return false;
        if (difference < 0) break;
        order[j] = order[j - 1];
      }
      order[j] = member;
    }
    return true;
  }
}

/** Objects whose members must be reordered, and the pass that does it. */
class Reordering {
  constructor(lineLength) {
    const members = (lineLength >> 2) + 2;
    this.memberStart = new Int32Array(members);
    this.memberEnd = new Int32Array(members);
    this.memberCount = 0;
    this.objects = []; // { open, close, first, last }: braces, then sorted members
  }

  clear() {
    this.memberCount = 0;
    if (this.objects.length > 0) this.objects = [];
  }

  /** Note an object whose members have just been sorted on the stack. */
  add(members, base, close) {
    const first = this.memberCount;
    const count = members.top - base;
    for (let i = 0; i < count; i++) {
      this.memberStart[first + i] = members.start[members.order[i]];
      this.memberEnd[first + i] = members.end[members.order[i]];
    }
    this.memberCount += count;
    const open = members.start[base] - 1;
    this.objects.push({ open, close, first, last: first + count });
  }

  /** Rewrite out[from..to) with every noted object's members in order. */
  apply(out, from, to) {
    const source = Uint8Array.prototype.slice.call(out, from, to);
    const objects = this.objects.sort((a, b) => a.open - b.open);
    const frames = []; // objects being written
    let at = from;
    let position = 0; // the source range being copied
    let limit = to - from;
    for (;;) {
      const object = objects[this.firstObjectFrom(position)];
      if (object !== undefined && object.open < limit) {
        at = copy(source, position, object.open + 1, out, at);
        frames.push({ object, next: object.first, limit });
      } else {
        at = copy(source, position, limit, out, at);
        if (frames.length === 0) return;
      }
      const frame = frames[frames.length - 1];
      if (frame.next === frame.object.last) {
        frames.pop();
        position = frame.object.close;
        limit = frame.limit;
      } else {
        if (frame.next > frame.object.first) out[at++] = COMMA;
        position = this.memberStart[frame.next];
        limit = this.memberEnd[frame.next];
        frame.next++;
      }
    }
  }

  /** Index of the first noted object that opens at or after `position`. */
  firstObjectFrom(position) {
    const { objects } = this;
    let low = 0;
    let high = objects.length;
    while (low < high) {
      const middle = (low + high) >>> 1;
      if (objects[middle].open < position) low = middle + 1;
      else high = middle;
    }
    return low;
  }
}

/**
 * Methods that parse return true, or false after setting `error`. Reading at
 * `end` is harmless: there is a newline or nothing, and neither is valid JSON.
 */
class Canonicalizer {
  constructor() {
    this.capacity = 0;
    this.reserve(1 << 12);
  }

  /** Make room for a line of this length. Untouched memory is never resident. */
  reserve(length) {
    if (length <= this.capacity) return;
    this.capacity = Math.max(length, 2 * this.capacity);
    this.containers = new Int32Array(this.capacity + 1);
    this.members = new MemberStack(this.capacity);
    this.reordering = new Reordering(this.capacity);
  }

  /**
   * Write the canonical form of src[start..end) to `out` at `at`, and return the
   * position after it, or -1 after setting `error`. It needs at most twice the
   * length of the input.
   */
  run(src, start, end, out, at) {
    this.reserve(end - start);
    this.members.clear();
    this.reordering.clear();
    this.src = src;
    this.pos = start;
    this.end = end;
    this.out = out;
    this.base = at; // member positions are relative to this
    this.at = at;
    this.depth = 0;
    if (!this.document()) {
      // Parsing stopped at the first other problem, so any duplicate came before it.
      if (this.error !== DUP && this.openObjectsHaveDuplicate()) this.error = DUP;
      return -1;
    }
    if (this.reordering.objects.length > 0) this.reordering.apply(out, at, this.at);
    return this.at;
  }

  fail(error) {
    this.error = error;
    return false;
  }

  /** Skip blanks and return the next byte. */
  peek() {
    const { src } = this;
    let c = src[this.pos];
    while (c === 0x20 || c === 0x09 || c === 0x0d) c = src[++this.pos];
    return this.pos < this.end ? c : -1;
  }

  document() {
    const { containers, out } = this;
    for (;;) {
      // A value starts here.
      const c = this.peek();
      if (c === OPEN_OBJECT || c === OPEN_ARRAY) {
        this.pos++;
        out[this.at++] = c;
        containers[this.depth++] = c === OPEN_OBJECT ? this.members.top : ARRAY;
        if (this.peek() !== (c === OPEN_OBJECT ? CLOSE_OBJECT : CLOSE_ARRAY)) {
          if (c === OPEN_OBJECT && !this.key()) return false;
          continue;
        }
      } else if (!this.scalar(c)) {
        return false;
      }

      // A value has ended, or an empty container is about to.
      let afterValue = !(c === OPEN_OBJECT || c === OPEN_ARRAY);
      for (;;) {
        const next = this.peek();
        if (this.depth === 0) return next === -1 || this.fail(SYNTAX);
        const isArray = containers[this.depth - 1] === ARRAY;
        if (next === COMMA && afterValue) {
          if (!isArray) this.endMember();
          this.pos++;
          out[this.at++] = COMMA;
          if (!isArray && !this.key()) return false;
          break;
        }
        if (next !== (isArray ? CLOSE_ARRAY : CLOSE_OBJECT)) return this.fail(SYNTAX);
        if (!isArray) {
          if (afterValue) this.endMember();
          if (!this.closeObject()) return false;
        }
        this.pos++;
        this.depth--;
        out[this.at++] = next;
        afterValue = true;
      }
    }
  }

  endMember() {
    this.members.end[this.members.top - 1] = this.at - this.base;
  }

  closeObject() {
    const { members } = this;
    const base = this.containers[this.depth - 1];
    if (!members.isAscending(base, members.top)) {
      if (!members.sort(base, members.top)) return this.fail(DUP);
      this.reordering.add(members, base, this.at - this.base);
    }
    members.truncate(base);
    return true;
  }

  openObjectsHaveDuplicate() {
    const { members, containers } = this;
    let top = members.top;
    for (let i = this.depth - 1; i >= 0; i--) {
      const base = containers[i];
      if (base === ARRAY) continue;
      if (!members.isAscending(base, top) && !members.sort(base, top)) return true;
      top = base;
    }
    return false;
  }

  /** A member's key and colon. */
  key() {
    const { members } = this;
    if (this.peek() !== QUOTE) return this.fail(SYNTAX);
    const start = this.at - this.base;
    const keyStart = members.keyTop;
    if (!this.string(true)) return false;
    members.start[members.top] = start;
    members.keyStart[members.top] = keyStart;
    members.keyEnd[members.top] = members.keyTop;
    members.top++;
    if (this.peek() !== COLON) return this.fail(SYNTAX);
    this.pos++;
    this.out[this.at++] = COLON;
    return true;
  }

  scalar(c) {
    if (c === QUOTE) return this.string(false);
    if (c === MINUS || isDigit(c)) return this.number();
    const literal = LITERALS.get(c);
    if (literal === undefined) return this.fail(SYNTAX);
    for (let i = 0; i < literal.length; i++) {
      if (this.src[this.pos + i] !== literal[i]) return this.fail(SYNTAX);
    }
    this.pos += literal.length;
    this.at = copy(literal, 0, literal.length, this.out, this.at);
    return true;
  }

  string(isKey) {
    const { src, end, out, members } = this;
    const { keyBytes } = members;
    let pos = this.pos + 1;
    let at = this.at;
    let keyTop = members.keyTop;
    out[at++] = QUOTE;
    while (pos < end) {
      const c = src[pos++];
      if (c === QUOTE) {
        out[at++] = QUOTE;
        this.pos = pos;
        this.at = at;
        if (isKey) members.keyTop = keyTop;
        return true;
      }
      if (c < 0x20) break;
      if (c !== BACKSLASH) {
        out[at++] = c;
        if (isKey) keyBytes[keyTop++] = c;
        continue;
      }

      let code;
      if (src[pos] === LOWER_U) {
        code = this.hex4(pos + 1);
        if (code < 0) break;
        pos += 5;
        if ((code & 0xfc00) === 0xdc00) return this.fail(SURROGATE);
        if ((code & 0xfc00) === 0xd800) {
          const escaped = src[pos] === BACKSLASH && src[pos + 1] === LOWER_U;
          const low = escaped ? this.hex4(pos + 2) : -1;
          if ((low & 0xfc00) !== 0xdc00) return this.fail(SURROGATE);
          code = 0x10000 + ((code & 0x3ff) << 10) + (low & 0x3ff);
          pos += 6;
        }
      } else {
        code = pos < end ? SIMPLE_ESCAPES[src[pos++]] : 0;
        if (code === 0) break;
      }
      const escape = code < 0x80 ? CANONICAL_ESCAPES[code] : null;
      at = escape === null ? writeUtf8(out, at, code) : copy(escape, 0, escape.length, out, at);
      if (isKey) keyTop = writeUtf8(keyBytes, keyTop, code);
    }
    return this.fail(SYNTAX);
  }

  /** The value of four hex digits, or a negative number. */
  hex4(pos) {
    if (pos + 4 > this.end) return -1;
    const { src } = this;
    return (
      (HEX_VALUES[src[pos]] << 12) |
      (HEX_VALUES[src[pos + 1]] << 8) |
      (HEX_VALUES[src[pos + 2]] << 4) |
      HEX_VALUES[src[pos + 3]]
    );
  }

  number() {
    const { src, out } = this;
    let pos = this.pos;
    const negative = src[pos] === MINUS;
    if (negative) pos++;

    const integerStart = pos;
    if (src[pos] === ZERO) pos++;
    else while (isDigit(src[pos])) pos++;
    if (pos === integerStart) return this.fail(SYNTAX);
    const integerEnd = pos;

    let fractionStart = pos;
    if (src[pos] === DOT) {
      fractionStart = ++pos;
      while (isDigit(src[pos])) pos++;
      if (pos === fractionStart) return this.fail(SYNTAX);
    }
    const digitsEnd = pos;

    let exponent = 0;
    if ((src[pos] | 0x20) === LOWER_E) {
      pos++;
      const negativeExponent = src[pos] === MINUS;
      if (negativeExponent || src[pos] === 0x2b) pos++;
      const exponentStart = pos;
      for (; isDigit(src[pos]); pos++) {
        exponent = Math.min(exponent * 10 + src[pos] - ZERO, HUGE_EXPONENT);
      }
      if (pos === exponentStart) return this.fail(SYNTAX);
      if (negativeExponent) exponent = -exponent;
    }
    this.pos = pos;

    let first = integerStart;
    while (first < digitsEnd && (src[first] === ZERO || src[first] === DOT)) first++;
    if (first === digitsEnd) {
      out[this.at++] = ZERO;
      return true;
    }
    let last = digitsEnd - 1;
    while (src[last] === ZERO || src[last] === DOT) last--;
    exponent += last < integerEnd ? integerEnd - 1 - last : fractionStart - 1 - last;
    if (Math.abs(exponent) > MAX_EXPONENT) return this.fail(NUMBER);

    let at = this.at;
    if (negative) out[at++] = MINUS;
    for (let i = first; i <= last; i++) {
      if (src[i] !== DOT) out[at++] = src[i];
    }
    if (exponent !== 0) {
      const digits = String(exponent);
      out[at++] = LOWER_E;
      for (let i = 0; i < digits.length; i++) out[at++] = digits.charCodeAt(i);
    }
    this.at = at;
    return true;
  }
}

const canonicalizer = new Canonicalizer();

/** Write the result line for src[start..end) to `out`; return the position after it. */
function processLine(src, start, end, knownUtf8, out, at) {
  let error = "UTF8";
  if (knownUtf8 || isUtf8(src.subarray(start, end))) {
    const textStart = at + HASH_LENGTH + 1;
    const textEnd = canonicalizer.run(src, start, end, out, textStart);
    if (textEnd >= 0) {
      out.latin1Write(hash("sha256", out.subarray(textStart, textEnd)), at, HASH_LENGTH);
      out[textStart - 1] = 0x20;
      out[textEnd] = NEWLINE;
      return textEnd + 1;
    }
    error = canonicalizer.error;
  }
  return at + out.latin1Write(`ERR ${error}\n`, at);
}

function writeOutput(bytes) {
  return new Promise((resolve, reject) => {
    process.stdout.write(bytes, (error) => (error ? reject(error) : resolve()));
  });
}

async function main() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const input = Buffer.concat(chunks);
  chunks.length = 0;

  const knownUtf8 = isUtf8(input);
  let out = Buffer.allocUnsafe(2 * OUTPUT_CHUNK);
  let used = 0;

  // Millions of tiny lines fit in the input, so remember the results of some.
  const TINY_LINE = 8;
  const MAX_TINY_RESULTS = 100_000;
  const tinyResults = new Map();

  for (let start = 0; start < input.length; ) {
    let end = input[start] === NEWLINE ? start : input.indexOf(NEWLINE, start);
    if (end < 0) end = input.length;

    const needed = 2 * (end - start) + HASH_LENGTH + 64;
    if (used + needed > out.length || used > OUTPUT_CHUNK) {
      await writeOutput(out.subarray(0, used));
      used = 0;
      if (needed > out.length) out = Buffer.allocUnsafe(needed);
    }

    if (end - start <= TINY_LINE) {
      const line = start === end ? "" : input.latin1Slice(start, end);
      const known = tinyResults.get(line);
      if (known !== undefined) {
        used = copy(known, 0, known.length, out, used);
      } else {
        const from = used;
        used = processLine(input, start, end, knownUtf8, out, used);
        if (tinyResults.size < MAX_TINY_RESULTS) {
          tinyResults.set(line, Buffer.from(out.subarray(from, used)));
        }
      }
    } else {
      used = processLine(input, start, end, knownUtf8, out, used);
    }
    start = end + 1;
  }
  await writeOutput(out.subarray(0, used));
}

process.stdout.on("error", () => process.exit(1)); // the reader has gone away
await main();
<<<END>>>

<<<FILE ledger.sql>>>
-- Multi-tenant double-entry ledger for PostgreSQL 16.
--
-- Run once by a superuser, in one transaction, in an empty database.
-- meridian_owner owns everything but is itself subject to row-level security.
-- meridian_app gets three functions and one view, and no access to any table.

CREATE SCHEMA ledger AUTHORIZATION meridian_owner;
SET ROLE meridian_owner;

-- By default, every new function can be executed by PUBLIC.
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- ---- Tables ---------------------------------------------------------------

CREATE TABLE ledger.accounts (
    tenant_id  uuid   NOT NULL,
    account_id text   NOT NULL,
    currency   text   NOT NULL CHECK (currency COLLATE "C" ~ '^[A-Z]{3}$'),
    overdraft  bigint NOT NULL CHECK (overdraft >= 0),
    balance    bigint NOT NULL DEFAULT 0,  -- sum of the entries, kept by a trigger
    PRIMARY KEY (tenant_id, account_id)
) WITH (fillfactor = 80);  -- leaves room for in-page balance updates

CREATE TABLE ledger.transfers (
    transfer_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id       uuid   NOT NULL,
    idempotency_key text   NOT NULL,
    from_account    text   NOT NULL,
    to_account      text   NOT NULL,
    amount          bigint NOT NULL CHECK (amount > 0),
    UNIQUE (tenant_id, idempotency_key)
);

-- transfer_id has no foreign key, so that balanced opening entries can be loaded
-- directly. The zero-sum trigger below protects every transfer either way.
CREATE TABLE ledger.entries (
    entry_id    bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id   uuid        NOT NULL,
    account_id  text        NOT NULL,
    transfer_id bigint      NOT NULL,
    amount      bigint      NOT NULL,
    posted_at   timestamptz NOT NULL DEFAULT now() CHECK (isfinite(posted_at)),
    FOREIGN KEY (tenant_id, account_id) REFERENCES ledger.accounts
);
CREATE INDEX entries_by_account  ON ledger.entries (tenant_id, account_id, entry_id);
CREATE INDEX entries_by_transfer ON ledger.entries (tenant_id, transfer_id);

-- ---- Tenant isolation -----------------------------------------------------

-- The policy uses only built-in functions, because it also runs for meridian_app
-- when it reads the view. A missing or malformed tenant gives NULL: no rows.
DO $$
DECLARE
    v_table text;
BEGIN
    FOREACH v_table IN ARRAY ARRAY['accounts', 'transfers', 'entries'] LOOP
        EXECUTE format('ALTER TABLE ledger.%I ENABLE ROW LEVEL SECURITY', v_table);
        EXECUTE format('ALTER TABLE ledger.%I FORCE ROW LEVEL SECURITY', v_table);
        EXECUTE format($policy$
            CREATE POLICY tenant_isolation ON ledger.%I USING (
                tenant_id = CASE
                    WHEN pg_input_is_valid(current_setting('meridian.tenant', true), 'pg_catalog.uuid')
                    THEN current_setting('meridian.tenant', true)::uuid
                END)
        $policy$, v_table);
    END LOOP;
END
$$;

CREATE FUNCTION ledger.require_tenant() RETURNS uuid
LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_tenant text := current_setting('meridian.tenant', true);
BEGIN
    IF v_tenant IS NULL OR NOT pg_input_is_valid(v_tenant, 'pg_catalog.uuid') THEN
        RAISE EXCEPTION 'no valid tenant is set' USING ERRCODE = 'MD005';
    END IF;
    RETURN v_tenant::uuid;
END
$$;

-- ---- Integrity ------------------------------------------------------------

CREATE FUNCTION ledger.reject_change() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'ledger entries are immutable' USING ERRCODE = 'restrict_violation';
END
$$;

CREATE TRIGGER entries_are_immutable
    BEFORE UPDATE OR DELETE OR TRUNCATE ON ledger.entries
    FOR EACH STATEMENT EXECUTE FUNCTION ledger.reject_change();

-- Runs with the rights of whoever inserts, so that a superuser's bulk load
-- updates the balances of every tenant it touches.
CREATE FUNCTION ledger.apply_to_balances() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    UPDATE ledger.accounts a
       SET balance = (a.balance + d.delta)::bigint
      FROM (SELECT i.tenant_id, i.account_id, sum(i.amount) AS delta
              FROM inserted i
             GROUP BY i.tenant_id, i.account_id) d
     WHERE a.tenant_id = d.tenant_id AND a.account_id = d.account_id;
    RETURN NULL;
END
$$;

CREATE TRIGGER entries_update_balances
    AFTER INSERT ON ledger.entries
    REFERENCING NEW TABLE AS inserted
    FOR EACH STATEMENT EXECUTE FUNCTION ledger.apply_to_balances();

-- Deferred triggers run at commit, as whichever role is active then, hence
-- SECURITY DEFINER. The tenant is taken from the row, because the session may have
-- changed its own since; the SET clause restores the session's value afterwards.
CREATE FUNCTION ledger.check_transfer_balances() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET meridian.tenant = ''
AS $$
BEGIN
    PERFORM set_config('meridian.tenant', NEW.tenant_id::text, true);
    IF (SELECT sum(e.amount)
          FROM ledger.entries e
         WHERE e.tenant_id = NEW.tenant_id AND e.transfer_id = NEW.transfer_id
       ) IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION 'the entries of transfer % do not sum to zero', NEW.transfer_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER transfers_sum_to_zero
    AFTER INSERT ON ledger.entries
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ledger.check_transfer_balances();

-- Keep them active under session_replication_role = replica as well.
ALTER TABLE ledger.entries ENABLE ALWAYS TRIGGER entries_are_immutable;
ALTER TABLE ledger.entries ENABLE ALWAYS TRIGGER entries_update_balances;
ALTER TABLE ledger.entries ENABLE ALWAYS TRIGGER transfers_sum_to_zero;

-- ---- Interface ------------------------------------------------------------

-- True for a usable account name or key. The limit keeps it indexable.
CREATE FUNCTION ledger.is_name(p_text text) RETURNS boolean
LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT coalesce(p_text ~ '\S' AND octet_length(p_text) <= 1024, false)
$$;

CREATE FUNCTION ledger.open_account(p_account text, p_currency text, p_overdraft bigint DEFAULT 0)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_tenant uuid := ledger.require_tenant();
BEGIN
    IF NOT ledger.is_name(p_account) THEN
        RAISE EXCEPTION 'invalid account name' USING ERRCODE = 'MD004';
    END IF;
    IF p_currency IS NULL OR p_currency COLLATE "C" !~ '^[A-Z]{3}$' THEN
        RAISE EXCEPTION 'currency must be three capital letters' USING ERRCODE = 'MD004';
    END IF;
    IF p_overdraft IS NULL OR p_overdraft < 0 THEN
        RAISE EXCEPTION 'overdraft must not be negative' USING ERRCODE = 'MD004';
    END IF;

    INSERT INTO ledger.accounts (tenant_id, account_id, currency, overdraft)
    VALUES (v_tenant, p_account, p_currency, p_overdraft)
    ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'account already exists' USING ERRCODE = 'MD004';
    END IF;
END
$$;

CREATE FUNCTION ledger.post_transfer(p_key text, p_from text, p_to text, p_amount bigint,
                                     p_at timestamptz DEFAULT now())
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_tenant   uuid := ledger.require_tenant();
    v_transfer bigint;
    v_existing ledger.transfers%ROWTYPE;
    v_account  ledger.accounts%ROWTYPE;
    v_source   ledger.accounts%ROWTYPE;
    v_target   ledger.accounts%ROWTYPE;
BEGIN
    IF NOT (ledger.is_name(p_key) AND ledger.is_name(p_from) AND ledger.is_name(p_to)) THEN
        RAISE EXCEPTION 'invalid key or account name' USING ERRCODE = 'MD004';
    END IF;
    IF p_from = p_to THEN
        RAISE EXCEPTION 'accounts must differ' USING ERRCODE = 'MD004';
    END IF;
    IF p_amount IS NULL OR p_amount <= 0 THEN
        RAISE EXCEPTION 'amount must be positive' USING ERRCODE = 'MD004';
    END IF;
    IF p_at IS NULL OR NOT isfinite(p_at) THEN
        RAISE EXCEPTION 'invalid posting time' USING ERRCODE = 'MD004';
    END IF;

    -- Claim the key. If another session is using it, this waits for that session.
    INSERT INTO ledger.transfers AS t (tenant_id, idempotency_key, from_account, to_account, amount)
    VALUES (v_tenant, p_key, p_from, p_to, p_amount)
    ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
    RETURNING t.transfer_id INTO v_transfer;

    IF v_transfer IS NULL THEN
        SELECT t.* INTO STRICT v_existing
          FROM ledger.transfers t
         WHERE t.tenant_id = v_tenant AND t.idempotency_key = p_key;
        IF (v_existing.from_account, v_existing.to_account, v_existing.amount)
           IS DISTINCT FROM (p_from, p_to, p_amount) THEN
            RAISE EXCEPTION 'key was used with other arguments' USING ERRCODE = 'MD003';
        END IF;
        RETURN v_existing.transfer_id;
    END IF;

    -- Lock in account order, so that opposite transfers cannot deadlock.
    FOR v_account IN
        SELECT a.*
          FROM ledger.accounts a
         WHERE a.tenant_id = v_tenant AND a.account_id IN (p_from, p_to)
         ORDER BY a.account_id
           FOR NO KEY UPDATE
    LOOP
        IF v_account.account_id = p_from THEN
            v_source := v_account;
        ELSE
            v_target := v_account;
        END IF;
    END LOOP;

    IF v_source.account_id IS NULL OR v_target.account_id IS NULL THEN
        RAISE EXCEPTION 'unknown account' USING ERRCODE = 'MD002';
    END IF;
    IF v_source.currency <> v_target.currency THEN
        RAISE EXCEPTION 'accounts have different currencies' USING ERRCODE = 'MD004';
    END IF;
    IF v_source.balance::numeric - p_amount < -(v_source.overdraft::numeric) THEN
        RAISE EXCEPTION 'insufficient funds' USING ERRCODE = 'MD001';
    END IF;
    IF v_target.balance::numeric + p_amount > 9223372036854775807 THEN
        RAISE EXCEPTION 'balance overflow' USING ERRCODE = 'MD004';
    END IF;

    -- entry_id is assigned under the account locks, so it follows posting order.
    INSERT INTO ledger.entries (tenant_id, account_id, transfer_id, amount, posted_at)
    VALUES (v_tenant, p_from, v_transfer, -p_amount, p_at),
           (v_tenant, p_to,   v_transfer,  p_amount, p_at);
    RETURN v_transfer;
END
$$;

CREATE FUNCTION ledger.daily_balances(p_account text, p_from date, p_to date)
RETURNS TABLE (day date, closing bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_tenant uuid := ledger.require_tenant();
BEGIN
    IF NOT ledger.is_name(p_account) THEN
        RAISE EXCEPTION 'invalid account name' USING ERRCODE = 'MD004';
    END IF;
    IF p_from IS NULL OR p_to IS NULL OR NOT isfinite(p_from) OR NOT isfinite(p_to) THEN
        RAISE EXCEPTION 'invalid date range' USING ERRCODE = 'MD004';
    END IF;
    IF p_to < p_from OR p_to - p_from + 1 > 3660 THEN
        RAISE EXCEPTION 'date range is reversed or too long' USING ERRCODE = 'MD004';
    END IF;
    IF NOT EXISTS (SELECT FROM ledger.accounts a
                    WHERE a.tenant_id = v_tenant AND a.account_id = p_account) THEN
        RAISE EXCEPTION 'unknown account' USING ERRCODE = 'MD002';
    END IF;

    RETURN QUERY
    WITH movements AS (  -- everything before the range counts towards its first day
        SELECT greatest((e.posted_at AT TIME ZONE 'UTC')::date, p_from) AS on_day,
               sum(e.amount) AS total
          FROM ledger.entries e
         WHERE e.tenant_id = v_tenant
           AND e.account_id = p_account
           AND (e.posted_at AT TIME ZONE 'UTC')::date <= p_to
         GROUP BY 1
    )
    SELECT p_from + g.n,
           (sum(coalesce(m.total, 0)) OVER (ORDER BY g.n))::bigint
      FROM generate_series(0, p_to - p_from) AS g(n)
      LEFT JOIN movements m ON m.on_day = p_from + g.n
     ORDER BY g.n;
EXCEPTION
    WHEN numeric_value_out_of_range THEN  -- possible only with back-dated postings
        RAISE EXCEPTION 'balance overflow' USING ERRCODE = 'MD004';
END
$$;

-- Runs with its owner's rights, and so under the owner's row-level security.
-- Partitioning by account_id lets a filter on it reach the index.
CREATE VIEW ledger.statement AS
SELECT e.account_id,
       e.entry_id,
       e.transfer_id,
       e.amount,
       (sum(e.amount) OVER (PARTITION BY e.account_id ORDER BY e.entry_id))::bigint AS running_balance,
       e.posted_at
  FROM ledger.entries e;

-- ---- Privileges -----------------------------------------------------------

REVOKE ALL ON SCHEMA ledger FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA ledger FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA ledger FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ledger FROM PUBLIC;

GRANT USAGE ON SCHEMA ledger TO meridian_app;
GRANT SELECT ON ledger.statement TO meridian_app;
GRANT EXECUTE ON FUNCTION
    ledger.open_account(text, text, bigint),
    ledger.post_transfer(text, text, text, bigint, timestamptz),
    ledger.daily_balances(text, date, date)
TO meridian_app;

RESET ROLE;
<<<END>>>

<<<FILE SETTLE.cob>>>
*> Nightly interest batch. Reads one batch from standard input and prints
*> either the totals per account or the first error.
*>
*> Input is read with the C library's read(), not as a LINE SEQUENTIAL
*> file: the runtime drops, rejects or splits some hostile input there,
*> and how it does so differs between GnuCOBOL versions.
IDENTIFICATION DIVISION.
PROGRAM-ID. SETTLE.

DATA DIVISION.
WORKING-STORAGE SECTION.

*> ---- Input ----
01  WS-STDIN               BINARY-LONG VALUE 0.
01  WS-BUF-SIZE            BINARY-DOUBLE VALUE 65536.
01  WS-BUF                 PIC X(65536).
01  WS-FILL                BINARY-LONG VALUE 0.
01  WS-POS                 BINARY-LONG VALUE 0.
01  WS-CHAR                PIC X.
01  WS-AT-END              PIC X VALUE "N".
01  WS-LINE-DONE           PIC X.
01  WS-LINE-NO             PIC 9(9) COMP-5 VALUE 0.
01  WS-RAW-LEN             BINARY-DOUBLE.
*> Length of the line without its trailing spaces.
01  WS-LEN                 BINARY-DOUBLE.

01  WS-REC                 PIC X(40).
01  WS-HEADER REDEFINES WS-REC.
    05  FILLER             PIC X.
    05  H-YEAR             PIC 9(4).
    05  H-MONTH            PIC 9(2).
    05  H-DAY              PIC 9(2).
    05  H-BATCH            PIC 9(6).
    05  FILLER             PIC X(25).
01  WS-DETAIL REDEFINES WS-REC.
    05  FILLER             PIC X.
    05  D-ACCOUNT          PIC 9(10).
    05  D-PRINCIPAL        PIC 9(12).
    05  D-PRINCIPAL-END    PIC X.
    05  D-RATE             PIC 9(6).
    05  D-DAYS             PIC 9(3).
    05  FILLER             PIC X(7).
01  WS-TRAILER REDEFINES WS-REC.
    05  FILLER             PIC X.
    05  T-COUNT            PIC 9(7).
    05  T-HASH             PIC 9(14).
    05  T-NET              PIC 9(14).
    05  T-NET-END          PIC X.
    05  FILLER             PIC X(3).

*> ---- Batch state ----
*> H: header expected, D: detail or trailer expected, E: end expected.
01  WS-EXPECT              PIC X VALUE "H".
01  WS-ERROR               PIC X(7) VALUE SPACES.
01  WS-ERROR-LINE          PIC 9(7).
01  WS-TRAILER-BAD         PIC X VALUE "N".
01  WS-TRAILER-LINE        PIC 9(7).

01  WS-MONTH-LENGTHS       PIC X(24) VALUE "312831303130313130313031".
01  WS-MONTH-TABLE REDEFINES WS-MONTH-LENGTHS.
    05  WS-MONTH-LENGTH    PIC 9(2) OCCURS 12 TIMES.
01  WS-LAST-DAY            PIC 9(2).

*> Last digit of a zoned field: +0 to +9, then -0 to -9.
01  WS-ZONED-DIGITS        PIC X(20) VALUE "{ABCDEFGHI}JKLMNOPQR".
01  WS-ZONED-CHAR          PIC X.
01  WS-ZONED-INDEX         BINARY-LONG.
01  WS-LAST-DIGIT          BINARY-LONG.
01  WS-NEGATIVE            PIC X.

*> ---- Arithmetic, in cents ----
01  WS-MAX-TOTAL           PIC S9(18) COMP-5 VALUE 99999999999999999.
01  WS-AMOUNT              PIC S9(18) COMP-5.
01  WS-PRINCIPAL           PIC S9(18) COMP-5.
01  WS-INTEREST            PIC S9(18) COMP-5.
01  WS-PRODUCT             PIC 9(22) COMP-3.
*> Principal in cents times rate times days, divided by this, is the
*> interest in cents: 10000 (rate scale) x 100 (percent) x 360 (days).
01  WS-DIVISOR             PIC 9(9) COMP-5 VALUE 360000000.
01  WS-HALF-DIVISOR        PIC 9(9) COMP-5 VALUE 180000000.
01  WS-REMAINDER           PIC 9(9) COMP-5.
01  WS-HALF                PIC S9(18) COMP-5.
01  WS-ODD                 PIC S9(18) COMP-5.

01  WS-DETAIL-COUNT        PIC 9(9) COMP-5 VALUE 0.
01  WS-HASH                PIC 9(18) COMP-5 VALUE 0.
01  WS-HASH-HIGH           PIC 9(18) COMP-5.
01  WS-HASH-LOW            PIC 9(18) COMP-5.
*> A million 13-digit principals can exceed 64 bits.
01  WS-NET                 PIC S9(20) COMP-3 VALUE 0.
01  WS-TOTAL-INTEREST      PIC S9(18) COMP-5 VALUE 0.
01  WS-NEW-PRINCIPAL       PIC S9(18) COMP-5.
01  WS-NEW-INTEREST        PIC S9(18) COMP-5.
01  WS-NEW-TOTAL           PIC S9(18) COMP-5.

01  WS-ACCOUNT-COUNT       BINARY-LONG VALUE 0.
01  WS-LAST-ACCOUNT        PIC 9(10) VALUE 0.
01  WS-IS-NEW              PIC X.
01  WS-ROW                 BINARY-LONG.
01  WS-ACCOUNTS.
    05  WS-ACCOUNT-ROW OCCURS 100000 TIMES.
        10  A-ACCOUNT      PIC 9(10).
        10  A-PRINCIPAL    PIC S9(18) COMP-5.
        10  A-INTEREST     PIC S9(18) COMP-5.

*> ---- Output ----
01  WS-ACCOUNT-LINE.
    05  O-ACCOUNT          PIC 9(10).
    05  FILLER             PIC X VALUE SPACE.
    05  O-PRINCIPAL        PIC +9(17).
    05  FILLER             PIC X VALUE SPACE.
    05  O-INTEREST         PIC +9(17).
01  WS-TOTAL-LINE.
    05  FILLER             PIC X(6) VALUE "TOTAL ".
    05  O-COUNT            PIC 9(7).
    05  FILLER             PIC X VALUE SPACE.
    05  O-TOTAL            PIC +9(17).

PROCEDURE DIVISION.
MAIN-LOGIC.
    PERFORM NEXT-LINE
    PERFORM UNTIL WS-AT-END = "Y" OR WS-ERROR NOT = SPACES
        ADD 1 TO WS-LINE-NO
        PERFORM CHECK-LINE
        IF WS-ERROR = SPACES
            PERFORM NEXT-LINE
        ELSE
            MOVE WS-LINE-NO TO WS-ERROR-LINE
        END-IF
    END-PERFORM
    IF WS-ERROR = SPACES
        PERFORM CHECK-END
    END-IF
    IF WS-ERROR = SPACES
        PERFORM PRINT-REPORT
    ELSE
        DISPLAY "ERR " FUNCTION TRIM(WS-ERROR) " " WS-ERROR-LINE
    END-IF
*>  Read what is left, so that the writer does not see a broken pipe.
    PERFORM FILL-BUFFER
    PERFORM UNTIL WS-FILL = 0
        PERFORM FILL-BUFFER
    END-PERFORM
    MOVE 0 TO RETURN-CODE
    STOP RUN.

*> ---- Reading lines ----

FILL-BUFFER.
    CALL "read" USING BY VALUE WS-STDIN
                      BY REFERENCE WS-BUF
                      BY VALUE WS-BUF-SIZE
                RETURNING WS-FILL
    END-CALL
    IF WS-FILL < 0
        MOVE 0 TO WS-FILL
    END-IF
    MOVE 0 TO WS-POS.

*> Put the next line into WS-REC and its trimmed length into WS-LEN, or
*> set WS-AT-END.
NEXT-LINE.
    MOVE "N" TO WS-LINE-DONE
*>  Fast path for a detail that is complete in the buffer. If one of its
*>  33 characters is itself a newline, the real line is too short and the
*>  block fails the detail checks: FORMAT on the same line either way.
    IF WS-FILL - WS-POS >= 34
        IF WS-BUF(WS-POS + 34:1) = X"0A"
                AND WS-BUF(WS-POS + 1:1) = "D"
                AND WS-BUF(WS-POS + 33:1) NOT = SPACE
            MOVE WS-BUF(WS-POS + 1:33) TO WS-REC
            MOVE 33 TO WS-LEN
            ADD 34 TO WS-POS
            MOVE "Y" TO WS-LINE-DONE
        END-IF
    END-IF
    IF WS-LINE-DONE = "N"
        PERFORM NEXT-LINE-BY-CHARACTER
    END-IF.

NEXT-LINE-BY-CHARACTER.
    MOVE SPACES TO WS-REC
    MOVE 0 TO WS-RAW-LEN
    MOVE 0 TO WS-LEN
    PERFORM UNTIL WS-LINE-DONE = "Y"
        IF WS-POS >= WS-FILL
            PERFORM FILL-BUFFER
        END-IF
        IF WS-FILL = 0
            MOVE "Y" TO WS-LINE-DONE
            IF WS-RAW-LEN = 0
                MOVE "Y" TO WS-AT-END
            END-IF
        ELSE
            ADD 1 TO WS-POS
            MOVE WS-BUF(WS-POS:1) TO WS-CHAR
            IF WS-CHAR = X"0A"
                MOVE "Y" TO WS-LINE-DONE
            ELSE
                ADD 1 TO WS-RAW-LEN
                IF WS-CHAR NOT = SPACE
                    MOVE WS-RAW-LEN TO WS-LEN
                    IF WS-RAW-LEN <= 40
                        MOVE WS-CHAR TO WS-REC(WS-RAW-LEN:1)
                    END-IF
                END-IF
            END-IF
        END-IF
    END-PERFORM.

*> ---- Checking lines ----

CHECK-LINE.
    EVALUATE TRUE
        WHEN WS-EXPECT = "D" AND WS-REC(1:1) = "D" AND WS-LEN = 33
            PERFORM CHECK-DETAIL
        WHEN WS-EXPECT = "D" AND WS-REC(1:1) = "T" AND WS-LEN = 37
            PERFORM CHECK-TRAILER
        WHEN WS-EXPECT = "H" AND WS-REC(1:1) = "H" AND WS-LEN = 15
            PERFORM CHECK-HEADER
        WHEN OTHER
            MOVE "FORMAT" TO WS-ERROR
    END-EVALUATE.

CHECK-HEADER.
    IF WS-REC(2:14) IS NOT NUMERIC
        MOVE "FORMAT" TO WS-ERROR
    ELSE
        IF H-YEAR = 0 OR H-MONTH = 0 OR H-MONTH > 12
            MOVE "FORMAT" TO WS-ERROR
        ELSE
            MOVE WS-MONTH-LENGTH(H-MONTH) TO WS-LAST-DAY
            IF H-MONTH = 2 AND FUNCTION MOD(H-YEAR, 4) = 0
                    AND (FUNCTION MOD(H-YEAR, 100) NOT = 0
                         OR FUNCTION MOD(H-YEAR, 400) = 0)
                MOVE 29 TO WS-LAST-DAY
            END-IF
            IF H-DAY = 0 OR H-DAY > WS-LAST-DAY
                MOVE "FORMAT" TO WS-ERROR
            END-IF
        END-IF
    END-IF
    MOVE "D" TO WS-EXPECT.

CHECK-DETAIL.
    MOVE D-PRINCIPAL-END TO WS-ZONED-CHAR
    PERFORM DECODE-ZONED-CHAR
    EVALUATE TRUE
        WHEN WS-REC(2:22) IS NOT NUMERIC
        WHEN WS-REC(25:9) IS NOT NUMERIC
        WHEN WS-ZONED-INDEX > 20
            MOVE "FORMAT" TO WS-ERROR
        WHEN D-DAYS = 0 OR D-DAYS > 366
            MOVE "FORMAT" TO WS-ERROR
        WHEN D-ACCOUNT < WS-LAST-ACCOUNT
            MOVE "SEQ" TO WS-ERROR
        WHEN WS-DETAIL-COUNT >= 1000000
            MOVE "LIMIT" TO WS-ERROR
        WHEN OTHER
            PERFORM COMPUTE-INTEREST
            PERFORM POST-DETAIL
    END-EVALUATE.

*> Set WS-PRINCIPAL and WS-INTEREST, rounding half to even.
COMPUTE-INTEREST.
    COMPUTE WS-AMOUNT = D-PRINCIPAL * 10 + WS-LAST-DIGIT
    COMPUTE WS-PRODUCT = WS-AMOUNT * D-RATE * D-DAYS
    DIVIDE WS-PRODUCT BY WS-DIVISOR
        GIVING WS-INTEREST REMAINDER WS-REMAINDER
    IF WS-REMAINDER > WS-HALF-DIVISOR
        ADD 1 TO WS-INTEREST
    END-IF
    IF WS-REMAINDER = WS-HALF-DIVISOR
        DIVIDE WS-INTEREST BY 2 GIVING WS-HALF REMAINDER WS-ODD
        ADD WS-ODD TO WS-INTEREST
    END-IF
    MOVE WS-AMOUNT TO WS-PRINCIPAL
    IF WS-NEGATIVE = "Y"
        COMPUTE WS-PRINCIPAL = 0 - WS-PRINCIPAL
        COMPUTE WS-INTEREST = 0 - WS-INTEREST
    END-IF.

*> Add the detail to its account and to the batch totals, within limits.
POST-DETAIL.
    MOVE "N" TO WS-IS-NEW
    IF WS-ACCOUNT-COUNT = 0 OR D-ACCOUNT NOT = WS-LAST-ACCOUNT
        MOVE "Y" TO WS-IS-NEW
    END-IF
    MOVE WS-PRINCIPAL TO WS-NEW-PRINCIPAL
    MOVE WS-INTEREST TO WS-NEW-INTEREST
    IF WS-IS-NEW = "N"
        ADD A-PRINCIPAL(WS-ACCOUNT-COUNT) TO WS-NEW-PRINCIPAL
        ADD A-INTEREST(WS-ACCOUNT-COUNT) TO WS-NEW-INTEREST
    END-IF
    ADD WS-TOTAL-INTEREST WS-INTEREST GIVING WS-NEW-TOTAL
    IF (WS-IS-NEW = "Y" AND WS-ACCOUNT-COUNT >= 100000)
            OR WS-NEW-PRINCIPAL > WS-MAX-TOTAL
            OR WS-NEW-PRINCIPAL < - WS-MAX-TOTAL
            OR WS-NEW-INTEREST > WS-MAX-TOTAL
            OR WS-NEW-INTEREST < - WS-MAX-TOTAL
            OR WS-NEW-TOTAL > WS-MAX-TOTAL
            OR WS-NEW-TOTAL < - WS-MAX-TOTAL
        MOVE "LIMIT" TO WS-ERROR
    ELSE
        IF WS-IS-NEW = "Y"
            ADD 1 TO WS-ACCOUNT-COUNT
            MOVE D-ACCOUNT TO A-ACCOUNT(WS-ACCOUNT-COUNT)
            MOVE D-ACCOUNT TO WS-LAST-ACCOUNT
        END-IF
        MOVE WS-NEW-PRINCIPAL TO A-PRINCIPAL(WS-ACCOUNT-COUNT)
        MOVE WS-NEW-INTEREST TO A-INTEREST(WS-ACCOUNT-COUNT)
        MOVE WS-NEW-TOTAL TO WS-TOTAL-INTEREST
        ADD 1 TO WS-DETAIL-COUNT
        ADD D-ACCOUNT TO WS-HASH
        ADD WS-PRINCIPAL TO WS-NET
    END-IF.

*> A mismatch is only noted here: a line after the trailer takes priority.
CHECK-TRAILER.
    MOVE T-NET-END TO WS-ZONED-CHAR
    PERFORM DECODE-ZONED-CHAR
    IF WS-REC(2:35) IS NOT NUMERIC OR WS-ZONED-INDEX > 20
        MOVE "FORMAT" TO WS-ERROR
    ELSE
        COMPUTE WS-AMOUNT = T-NET * 10 + WS-LAST-DIGIT
        IF WS-NEGATIVE = "Y"
            COMPUTE WS-AMOUNT = 0 - WS-AMOUNT
        END-IF
        DIVIDE WS-HASH BY 100000000000000
            GIVING WS-HASH-HIGH REMAINDER WS-HASH-LOW
        IF T-COUNT NOT = WS-DETAIL-COUNT
                OR T-HASH NOT = WS-HASH-LOW
                OR WS-AMOUNT NOT = WS-NET
            MOVE "Y" TO WS-TRAILER-BAD
            MOVE WS-LINE-NO TO WS-TRAILER-LINE
        END-IF
        MOVE "E" TO WS-EXPECT
    END-IF.

*> From WS-ZONED-CHAR, set WS-LAST-DIGIT and WS-NEGATIVE. An invalid
*> character leaves WS-ZONED-INDEX above 20.
DECODE-ZONED-CHAR.
    PERFORM VARYING WS-ZONED-INDEX FROM 1 BY 1
            UNTIL WS-ZONED-INDEX > 20
            IF WS-ZONED-DIGITS(WS-ZONED-INDEX:1) = WS-ZONED-CHAR
                EXIT PERFORM
            END-IF
    END-PERFORM
    IF WS-ZONED-INDEX > 10
        MOVE "Y" TO WS-NEGATIVE
        COMPUTE WS-LAST-DIGIT = WS-ZONED-INDEX - 11
    ELSE
        MOVE "N" TO WS-NEGATIVE
        COMPUTE WS-LAST-DIGIT = WS-ZONED-INDEX - 1
    END-IF.

CHECK-END.
    IF WS-EXPECT NOT = "E"
        MOVE "FORMAT" TO WS-ERROR
        COMPUTE WS-ERROR-LINE = WS-LINE-NO + 1
    ELSE
        IF WS-TRAILER-BAD = "Y"
            MOVE "TRAILER" TO WS-ERROR
            MOVE WS-TRAILER-LINE TO WS-ERROR-LINE
        END-IF
    END-IF.

PRINT-REPORT.
    PERFORM VARYING WS-ROW FROM 1 BY 1 UNTIL WS-ROW > WS-ACCOUNT-COUNT
        MOVE A-ACCOUNT(WS-ROW) TO O-ACCOUNT
        MOVE A-PRINCIPAL(WS-ROW) TO O-PRINCIPAL
        MOVE A-INTEREST(WS-ROW) TO O-INTEREST
        DISPLAY WS-ACCOUNT-LINE
    END-PERFORM
    MOVE WS-DETAIL-COUNT TO O-COUNT
    MOVE WS-TOTAL-INTEREST TO O-TOTAL
    DISPLAY WS-TOTAL-LINE.
<<<END>>>

<<<FILE download.php>>>
<?php

declare(strict_types=1);

/** Serves private statement files through signed, expiring links. */

const DOWNLOAD_MAX_PATH = 512;
const DOWNLOAD_CHUNK = 65536;
const DOWNLOAD_COMMON_HEADERS = [
    'X-Content-Type-Options' => 'nosniff',
    'Cache-Control' => 'private, no-store',
];

final class Response
{
    public function __construct(
        public readonly int $status,
        public readonly array $headers,   // name => value
        public readonly \Closure $body,   // function ($out): void, writes to a stream
    ) {
    }
}

function handle_download(array $server, array $query, string $root, array $keys, int $now): Response
{
    $method = $server['REQUEST_METHOD'] ?? null;
    if ($method !== 'GET' && $method !== 'HEAD') {
        return download_refusal(405, 'Method not allowed', true, ['Allow' => 'GET, HEAD']);
    }
    $withBody = $method === 'GET';
    if (!download_link_is_valid($query, $keys, $now)) {
        return download_refusal(403, 'Forbidden', $withBody);
    }

    $file = download_quietly(static fn (): ?array => download_open($root, $query['f']));
    if ($file === null) {
        return download_refusal(404, 'Not found', $withBody);
    }
    [$handle, $size] = $file;

    $range = download_parse_range($server['HTTP_RANGE'] ?? null, $size);
    if ($range === false) {
        return download_refusal(416, 'Range not satisfiable', $withBody, ['Content-Range' => "bytes */$size"]);
    }
    [$first, $last] = $range ?? [0, $size - 1];
    $length = $last - $first + 1;

    $headers = DOWNLOAD_COMMON_HEADERS + [
        'Content-Type' => 'application/octet-stream',
        'Content-Length' => (string) $length,
        'Accept-Ranges' => 'bytes',
        'Content-Disposition' => download_disposition($query['f']),
    ];
    if ($range !== null) {
        $headers['Content-Range'] = "bytes $first-$last/$size";
    }
    $body = $withBody
        ? static function ($out) use ($handle, $first, $length): void {
            download_quietly(static fn () => download_send($handle, $first, $length, $out));
        }
        : static function ($out): void {
        };
    return new Response($range === null ? 200 : 206, $headers, $body);
}

/** Depends only on its arguments, so refusals for different reasons look the same. */
function download_refusal(int $status, string $message, bool $withBody, array $extra = []): Response
{
    $text = "$message\n";
    $headers = DOWNLOAD_COMMON_HEADERS + $extra + [
        'Content-Type' => 'text/plain; charset=utf-8',
        'Content-Length' => (string) strlen($text),
    ];
    return new Response($status, $headers, static function ($out) use ($text, $withBody): void {
        if ($withBody && is_resource($out)) {
            download_quietly(static fn () => fwrite($out, $text));
        }
    });
}

/**
 * Runs file operations without letting PHP report warnings. Files can vanish at
 * any moment, so return values are checked instead.
 */
function download_quietly(\Closure $work): mixed
{
    set_error_handler(static fn (): bool => true);
    try {
        return $work();
    } finally {
        restore_error_handler();
    }
}

function download_link_is_valid(array $query, array $keys, int $now): bool
{
    foreach (['f', 'e', 'k', 's'] as $name) {
        if (!is_string($query[$name] ?? null)) {
            return false;
        }
    }
    ['f' => $path, 'e' => $expiry, 'k' => $keyId, 's' => $signature] = $query;

    // Do the same work for an unknown key, so that timing does not reveal key ids.
    $key = $keys[$keyId] ?? null;
    $known = is_string($key) && $key !== '';
    $mac = hash_hmac('sha256', "GET\n$path\n$expiry\n$keyId", $known ? $key : 'unknown', true);
    $expected = rtrim(strtr(base64_encode($mac), '+/', '-_'), '=');

    return hash_equals($expected, $signature)
        && $known
        && preg_match('/\A[0-9]{1,12}\z/', $expiry) === 1
        && $now <= (int) $expiry;
}

/** @return array{resource, int}|null the opened file and its size */
function download_open(string $root, string $path): ?array
{
    if (strlen($path) > DOWNLOAD_MAX_PATH || strpbrk($path, "\\\0") !== false) {
        return null;
    }
    foreach (explode('/', $path) as $component) {
        if ($component === '' || $component[0] === '.') {
            return null;
        }
    }

    clearstatcache(true);
    $realRoot = str_contains($root, "\0") ? false : realpath($root);
    if ($realRoot === false) {
        return null;
    }
    $prefix = rtrim($realRoot, '/') . '/';
    $realPath = realpath($prefix . $path);
    if ($realPath === false || !str_starts_with($realPath, $prefix) || !is_file($realPath)) {
        return null;
    }

    // The path may be swapped at any time, so what counts is the file that was
    // really opened. "n" keeps the open from blocking if it is now a pipe.
    $handle = fopen($realPath, 'rbn');
    if ($handle === false) {
        return null;
    }
    $stat = fstat($handle);
    if ($stat === false || ($stat['mode'] & 0170000) !== 0100000
        || !download_is_inside($stat, $realPath, $prefix)) {
        fclose($handle);
        return null;
    }
    return [$handle, $stat['size']];
}

/** Whether the opened file, identified by its fstat() result, lies below $prefix. */
function download_is_inside(array $opened, string $realPath, string $prefix): bool
{
    $isSameFile = static fn (array|false $stat): bool => $stat !== false
        && $stat['dev'] === $opened['dev'] && $stat['ino'] === $opened['ino'];

    clearstatcache(true);
    // On Linux, the kernel knows the true path of every open file.
    foreach (scandir('/proc/self/fd') ?: [] as $descriptor) {
        $link = "/proc/self/fd/$descriptor";
        if ($descriptor[0] !== '.' && $isSameFile(stat($link))) {
            $truePath = readlink($link);
            return $truePath !== false && str_starts_with($truePath, $prefix);
        }
    }
    // Elsewhere, check that the path still leads to this file without symlinks.
    return realpath($realPath) === $realPath && $isSameFile(lstat($realPath));
}

/**
 * @return array{int, int}|false|null first and last byte, false if the range
 *     cannot be satisfied, null if there is no usable range
 */
function download_parse_range(mixed $header, int $size): array|false|null
{
    if (!is_string($header)
        || preg_match('/\Abytes=([0-9]*+)-([0-9]*+)\z/i', $header, $match) !== 1
        || ($match[1] === '' && $match[2] === '')) {
        return null;
    }
    [, $from, $to] = $match;
    if ($from === '') {
        $count = min(download_to_int($to), $size);
        return $count === 0 ? false : [$size - $count, $size - 1];
    }
    if ($to !== '' && download_is_greater($from, $to)) {
        return null;
    }
    $first = download_to_int($from);
    if ($first >= $size) {
        return false;
    }
    return [$first, $to === '' ? $size - 1 : min(download_to_int($to), $size - 1)];
}

/** Converts digits of any length; values that do not fit become PHP_INT_MAX. */
function download_to_int(string $digits): int
{
    $digits = ltrim($digits, '0');
    return strlen($digits) > 18 ? PHP_INT_MAX : (int) $digits;
}

function download_is_greater(string $a, string $b): bool
{
    $a = ltrim($a, '0');
    $b = ltrim($b, '0');
    return strlen($a) === strlen($b) ? strcmp($a, $b) > 0 : strlen($a) > strlen($b);
}

function download_disposition(string $path): string
{
    $slash = strrpos($path, '/');
    $name = $slash === false ? $path : substr($path, $slash + 1);
    // Only these characters get through, so a name can never break the header.
    $ascii = (string) preg_replace('/[^A-Za-z0-9._ -]/', '_', $name);
    $utf8 = preg_match('//u', $name) === 1 ? $name : $ascii;
    return "attachment; filename=\"$ascii\"; filename*=UTF-8''" . rawurlencode($utf8);
}

/** Copies part of the file, stopping early if it has shrunk or the client is gone. */
function download_send(mixed $handle, int $first, int $length, mixed $out): void
{
    if (!is_resource($handle) || !is_resource($out)) {
        return;
    }
    if (fseek($handle, $first) === 0) {
        while ($length > 0) {
            $chunk = fread($handle, min(DOWNLOAD_CHUNK, $length));
            if ($chunk === false || $chunk === '') {
                break;
            }
            $length -= strlen($chunk);
            while ($chunk !== '') {
                $written = fwrite($out, $chunk);
                if ($written === false || $written === 0) {
                    break 2;
                }
                $chunk = substr($chunk, $written);
            }
        }
    }
    fclose($handle);
}
<<<END>>>

<<<FILE TenantLimiter.cs>>>
using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;

namespace Meridian;

/// <summary>MaxWait may be <see cref="Timeout.InfiniteTimeSpan"/>.</summary>
public sealed record LimiterOptions(int TotalPermits, int MaxQueuePerTenant, TimeSpan MaxWait);

/// <summary>Thrown when a tenant already has as many waiters as it may have.</summary>
public sealed class LimiterRejectedException : Exception
{
    public LimiterRejectedException()
        : base("The tenant has too many waiting requests.")
    {
    }

    public LimiterRejectedException(string? message)
        : base(message)
    {
    }

    public LimiterRejectedException(string? message, Exception? innerException)
        : base(message, innerException)
    {
    }
}

/// <summary>Holds permits until it is disposed.</summary>
public sealed class Lease : IDisposable
{
    private readonly int _weight;
    private TenantLimiter? _limiter;

    internal Lease(TenantLimiter limiter, int weight)
    {
        _limiter = limiter;
        _weight = weight;
    }

    /// <summary>Returns the permits, once, from any thread.</summary>
    public void Dispose() => Interlocked.Exchange(ref _limiter, null)?.Return(_weight);
}

/// <summary>
/// Shares a fixed number of permits fairly among tenants.
/// </summary>
/// <remarks>
/// A waiter's fate is decided under the lock, by whoever takes it out of the queue,
/// so it has exactly one outcome. Its task is completed after the lock is released,
/// and runs its continuations asynchronously. Between calls, the waiter at the
/// front of the ring never fits; otherwise it would have been granted.
/// </remarks>
public sealed class TenantLimiter : IAsyncDisposable
{
    // The longest delay that system timers accept, about 49 days.
    private static readonly TimeSpan MaxTimerDelay = TimeSpan.FromMilliseconds(uint.MaxValue - 1L);

    private readonly int _totalPermits;
    private readonly int _maxQueuePerTenant;
    private readonly TimeSpan _maxWait;
    private readonly TimeProvider _time;

    private readonly Lock _gate = new();
    private readonly Dictionary<string, TenantQueue> _tenants = new(StringComparer.Ordinal);
    private readonly LinkedList<TenantQueue> _ring = new();
    private readonly TaskCompletionSource _drained = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private int _available;
    private int _activeLeases;
    private bool _disposed;

    public TenantLimiter(LimiterOptions options, TimeProvider time)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(time);
        ArgumentOutOfRangeException.ThrowIfLessThan(options.TotalPermits, 1, nameof(options));
        ArgumentOutOfRangeException.ThrowIfNegative(options.MaxQueuePerTenant, nameof(options));
        if (options.MaxWait < TimeSpan.Zero && options.MaxWait != Timeout.InfiniteTimeSpan)
        {
            throw new ArgumentOutOfRangeException(nameof(options), "MaxWait must not be negative.");
        }

        _totalPermits = options.TotalPermits;
        _maxQueuePerTenant = options.MaxQueuePerTenant;
        _maxWait = options.MaxWait > MaxTimerDelay ? MaxTimerDelay : options.MaxWait;
        _time = time;
        _available = options.TotalPermits;
    }

    public int AvailablePermits
    {
        get
        {
            lock (_gate)
            {
                return _available;
            }
        }
    }

    /// <summary>The number of tenants with at least one waiter.</summary>
    public int TrackedTenants
    {
        get
        {
            lock (_gate)
            {
                return _ring.Count;
            }
        }
    }

    public ValueTask<Lease> AcquireAsync(string tenant, int weight, CancellationToken cancellationToken = default)
    {
        ArgumentException.ThrowIfNullOrEmpty(tenant);
        ArgumentOutOfRangeException.ThrowIfLessThan(weight, 1);
        ArgumentOutOfRangeException.ThrowIfGreaterThan(weight, _totalPermits);

        Waiter waiter;
        lock (_gate)
        {
            if (_disposed)
            {
                return ValueTask.FromException<Lease>(DisposedError());
            }

            if (cancellationToken.IsCancellationRequested)
            {
                return ValueTask.FromCanceled<Lease>(cancellationToken);
            }

            if (_ring.Count == 0 && weight <= _available)
            {
                return new ValueTask<Lease>(TakePermits(weight));
            }

            bool isTracked = _tenants.TryGetValue(tenant, out TenantQueue? queue);
            if ((queue?.Waiters.Count ?? 0) >= _maxQueuePerTenant)
            {
                return ValueTask.FromException<Lease>(new LimiterRejectedException());
            }

            queue ??= new TenantQueue(tenant);
            if (!isTracked)
            {
                _tenants.Add(tenant, queue);
                _ring.AddLast(queue.Node);
            }

            waiter = new Waiter(this, queue, weight);
            queue.Waiters.AddLast(waiter.Node);
        }

        Arm(waiter, cancellationToken);
        return new ValueTask<Lease>(waiter.Completion.Task);
    }

    /// <summary>
    /// Fails all waiters and later calls, then completes once every lease has been returned.
    /// </summary>
    public ValueTask DisposeAsync()
    {
        List<Waiter> abandoned = [];
        bool drained;
        lock (_gate)
        {
            _disposed = true;
            foreach (TenantQueue queue in _ring)
            {
                foreach (Waiter waiter in queue.Waiters)
                {
                    waiter.IsQueued = false;
                    abandoned.Add(waiter);
                }
            }

            _ring.Clear();
            _tenants.Clear();
            drained = _activeLeases == 0;
        }

        foreach (Waiter waiter in abandoned)
        {
            waiter.StopWatching();
            waiter.Completion.TrySetException(DisposedError());
        }

        if (drained)
        {
            _drained.TrySetResult();
        }

        return new ValueTask(_drained.Task);
    }

    internal void Return(int weight)
    {
        List<Waiter>? granted;
        bool drained;
        lock (_gate)
        {
            _available += weight;
            _activeLeases--;
            granted = GrantWaiters();
            drained = _disposed && _activeLeases == 0;
        }

        Complete(granted);
        if (drained)
        {
            _drained.TrySetResult();
        }
    }

    private static ObjectDisposedException DisposedError() => new(nameof(TenantLimiter));

    /// <summary>
    /// Starts the timeout and watches the token. Both may call back at once, on this
    /// thread, so this happens outside the lock.
    /// </summary>
    private void Arm(Waiter waiter, CancellationToken cancellationToken)
    {
        ITimer? timer = null;
        CancellationTokenRegistration registration = default;
        try
        {
            if (_maxWait != Timeout.InfiniteTimeSpan)
            {
                timer = _time.CreateTimer(
                    static state => ((Waiter)state!).TimeOut(), waiter, _maxWait, Timeout.InfiniteTimeSpan);
            }

            registration = cancellationToken.UnsafeRegister(
                static (state, token) => ((Waiter)state!).Cancel(token), waiter);
        }
        catch (Exception error)
        {
            // Without this, a later grant would go to a caller that never sees it.
            timer?.Dispose();
            Leave(waiter, completion => completion.TrySetException(error));
            return;
        }

        lock (_gate)
        {
            if (waiter.IsQueued)
            {
                waiter.Timer = timer;
                waiter.Registration = registration;
                return;
            }
        }

        timer?.Dispose();
        registration.Unregister();
    }

    /// <summary>Takes a waiter out of the queue with the given outcome, unless it already has one.</summary>
    private void Leave(Waiter waiter, Action<TaskCompletionSource<Lease>> setOutcome)
    {
        List<Waiter>? granted;
        lock (_gate)
        {
            if (!waiter.IsQueued)
            {
                return;
            }

            Dequeue(waiter);
            if (waiter.Queue.Waiters.Count == 0)
            {
                RemoveTenant(waiter.Queue);
            }

            granted = GrantWaiters();
        }

        waiter.StopWatching();
        setOutcome(waiter.Completion);
        Complete(granted);
    }

    private static void Complete(List<Waiter>? granted)
    {
        if (granted is null)
        {
            return;
        }

        foreach (Waiter waiter in granted)
        {
            waiter.StopWatching();
            waiter.Completion.TrySetResult(waiter.Lease!);
        }
    }

    // The methods below require the lock.

    /// <summary>Grants waiters in ring order until the one at the front does not fit.</summary>
    private List<Waiter>? GrantWaiters()
    {
        List<Waiter>? granted = null;
        while (_ring.First?.Value is { } queue
            && queue.Waiters.First?.Value is { } waiter
            && waiter.Weight <= _available)
        {
            Dequeue(waiter);
            waiter.Lease = TakePermits(waiter.Weight);
            (granted ??= []).Add(waiter);
            if (queue.Waiters.Count == 0)
            {
                RemoveTenant(queue);
            }
            else
            {
                _ring.Remove(queue.Node);
                _ring.AddLast(queue.Node);
            }
        }

        return granted;
    }

    private Lease TakePermits(int weight)
    {
        Lease lease = new(this, weight);
        _available -= weight;
        _activeLeases++;
        return lease;
    }

    private static void Dequeue(Waiter waiter)
    {
        waiter.IsQueued = false;
        waiter.Queue.Waiters.Remove(waiter.Node);
    }

    private void RemoveTenant(TenantQueue queue)
    {
        _ring.Remove(queue.Node);
        _tenants.Remove(queue.Tenant);
    }

    private sealed class TenantQueue
    {
        public TenantQueue(string tenant)
        {
            Tenant = tenant;
            Node = new LinkedListNode<TenantQueue>(this);
        }

        public string Tenant { get; }

        public LinkedListNode<TenantQueue> Node { get; }

        public LinkedList<Waiter> Waiters { get; } = new();
    }

    private sealed class Waiter
    {
        private readonly TenantLimiter _limiter;

        public Waiter(TenantLimiter limiter, TenantQueue queue, int weight)
        {
            _limiter = limiter;
            Queue = queue;
            Weight = weight;
            Node = new LinkedListNode<Waiter>(this);
        }

        public TenantQueue Queue { get; }

        public int Weight { get; }

        public LinkedListNode<Waiter> Node { get; }

        public TaskCompletionSource<Lease> Completion { get; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

        // Written under the lock, and never again once IsQueued is false.
        public bool IsQueued { get; set; } = true;

        public Lease? Lease { get; set; }

        public ITimer? Timer { get; set; }

        public CancellationTokenRegistration Registration { get; set; }

        public void TimeOut() => _limiter.Leave(
            this,
            static completion => completion.TrySetException(
                new TimeoutException("No permits became available in time.")));

        public void Cancel(CancellationToken token) =>
            _limiter.Leave(this, completion => completion.TrySetCanceled(token));

        /// <summary>Unregister does not wait for a running callback, so this cannot deadlock.</summary>
        public void StopWatching()
        {
            Timer?.Dispose();
            Registration.Unregister();
        }
    }
}
<<<END>>>

<<<FILE DECISIONS.md>>>
# Decisions

Nothing here has been compiled or run.

## Stakeholder notes declined

- **Support, task 6** (log the whole request): breaks B1. Failures log the host, attempts, request size, and status or a fixed error text. To replay a delivery, send it again from the source system, which signs it afresh.
- **Platform, task 9** (`meridian_app` owns the schema): breaks B4, since an owner can drop triggers and policies. `meridian_owner` owns everything. `meridian_app` gets three functions and one view. Run migrations as `meridian_owner`.
- **Support, task 11** (`X-Debug-Signature`): breaks B1. It would hand anyone a valid signature for any file. All link problems give the same 403.

The Operations (task 5) and Finance (task 10) notes are implemented.

## Assumptions

- **2, 10:** After an error, the remaining input is read and discarded.
- **5:** Callers waiting on a transfer that ends `INVALID` (overflow) get that result, counted as replayed; it is not remembered. Negative opening balances are rejected.
- **6:** Failed lookups are network errors and are retried. An attempt tries each checked address in turn. Host names must be ASCII (punycode). A gzip response is decoded even though none is requested. TLS uses the system clock, not `Now`.
- **7:** A bigint string over 40 characters is `type`. A tag value deeper than 500 is `depth`.
- **8:** A high surrogate followed by a malformed escape is `SURROGATE`.
- **9:** Account names and keys over 1,024 bytes, and infinite times or dates, are `MD004`. A reused key is reported before an unknown account. `entries.transfer_id` has no foreign key, so balanced opening entries can be loaded directly. Database-level defaults (`CONNECT`, `TEMP`) are unchanged; the functions do not trust temporary objects.
- **10:** Input is read through libc `read()`, because `LINE SEQUENTIAL` treats control characters and long lines differently between GnuCOBOL versions.
- **11:** Empty path components are 404. An empty secret counts as an unknown key. The opened file's true location comes from `/proc/self/fd`; without `/proc`, a weaker path and inode check is used.
- **12:** An empty tenant name is an argument error. `MaxWait` may be infinite, and is capped at about 49 days otherwise.
<<<END>>>