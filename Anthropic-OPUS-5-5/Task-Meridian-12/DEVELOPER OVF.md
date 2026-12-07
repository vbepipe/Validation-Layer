<<<FILE fee.py>>>
"""Evaluate fee formulas written by untrusted merchants.

Each line passes through three separate stages:

1. TOKEN splits the raw bytes into tokens.
2. Compiler parses them, driven by the BINARY precedence table, checks all
   static errors and emits flat postfix code with jumps.
3. evaluate runs that code on an explicit stack.

Nothing recurses: formulas may be nested 200,000 levels deep, and raising
Python's recursion limit that far risks a crash or exhausts memory.
"""

import operator
import re
import sys

INT_MIN = -(2**63)
INT_MAX = 2**63 - 1
MAX_DIGITS = 19  # digits in INT_MAX

# The final alternative yields every other byte as a one-byte token. Operators
# are recognized later; whatever the parser does not know is a syntax error.
TOKEN = re.compile(rb"[0-9]+|[A-Za-z_][A-Za-z0-9_]*|&&|\|\||[=!<>]=|[^ \t]")
END = b"\n"  # cannot occur inside a line, so it is a safe end marker
DIGITS = frozenset(b"0123456789")
NAME_START = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_")

# Control opcodes. In compiled code an int is a value to push, a str is one of
# these opcodes, and anything else is the function of a binary operator.
NEG, NOT, BOOL, CALL = "NEG", "NOT", "BOOL", "CALL"
JUMP, JUMP_IF_ZERO, AND, OR = "JUMP", "JUMP_IF_ZERO", "AND", "OR"

# Precedence levels, loosest first. A barrier stops all reduction.
BARRIER, TERNARY, OR_LEVEL, AND_LEVEL, EQUAL, COMPARE, SUM, PRODUCT, UNARY = range(9)

# What a barrier on the operator stack stands for.
BOTTOM, PAREN, ARGUMENTS, THEN = "BOTTOM", "PAREN", "ARGUMENTS", "THEN"


def divide(a, b):
    """Integer division truncated toward zero, without floats."""
    quotient = abs(a) // abs(b)
    return quotient if (a < 0) == (b < 0) else -quotient


def remainder(a, b):
    """Remainder with the sign of the dividend."""
    rest = abs(a) % abs(b)
    return -rest if a < 0 else rest


def muldiv(arguments):
    """a*b/c with an exact product, rounded half to even."""
    a, b, c = arguments
    product = a * b
    if c < 0:
        product, c = -product, -c
    quotient, rest = divmod(product, c)
    if 2 * rest > c or (2 * rest == c and quotient & 1):
        quotient += 1
    return quotient


# Comparison functions return bool, which is an int and prints as 0 or 1.
BINARY = {
    b"||": (OR_LEVEL, OR),
    b"&&": (AND_LEVEL, AND),
    b"==": (EQUAL, operator.eq),
    b"!=": (EQUAL, operator.ne),
    b"<": (COMPARE, operator.lt),
    b"<=": (COMPARE, operator.le),
    b">": (COMPARE, operator.gt),
    b">=": (COMPARE, operator.ge),
    b"+": (SUM, operator.add),
    b"-": (SUM, operator.sub),
    b"*": (PRODUCT, operator.mul),
    b"/": (PRODUCT, divide),
    b"%": (PRODUCT, remainder),
}

# name: (function of the argument list, exact argument count or 0 for "1+")
FUNCTIONS = {
    b"min": (min, 0),
    b"max": (max, 0),
    b"abs": (lambda arguments: abs(arguments[0]), 1),
    b"muldiv": (muldiv, 3),
}


def read_literal(digits):
    """Return the literal's value, or None if it is above INT_MAX.

    The length is checked before int(): Python refuses strings of more than
    4,300 digits, and lifting that limit makes conversion superlinear.
    """
    if len(digits) >= MAX_DIGITS:
        digits = digits.lstrip(b"0") or b"0"
        if len(digits) > MAX_DIGITS:
            return None
    value = int(digits)
    return value if value <= INT_MAX else None


class FormulaSyntaxError(Exception):
    """The line does not follow the grammar."""


class Compiler:
    """Translates one line into postfix code.

    levels and operators together form one stack of pending operators and
    barriers: the precedence level of each entry, and what it stands for.
    """

    __slots__ = (
        "tokens", "at", "variables", "code",
        "levels", "operators", "marks", "error", "error_at",
    )

    def __init__(self, line, variables):
        self.tokens = TOKEN.findall(line)
        self.tokens.append(END)
        self.at = 0  # position of the next token
        self.variables = variables
        self.code = []
        self.levels = [BARRIER]
        self.operators = [BOTTOM]
        # ARGUMENTS barriers keep their name position and argument count here,
        # and THEN barriers the position of their unfilled jump target.
        self.marks = []
        self.error = None  # leftmost static error so far
        self.error_at = len(self.tokens)

    def translate(self):
        """Return (code, None), or (None, error code) for a static error."""
        self.read_operand()
        while self.read_operator():
            self.read_operand()
        return (self.code, None) if self.error is None else (None, self.error)

    # ---- Parsing ----

    def read_operand(self):
        """Read prefixes and opening parentheses, then one literal or variable."""
        tokens = self.tokens
        at = self.at
        while True:
            token = tokens[at]
            first = token[0]
            if first in DIGITS:
                value = read_literal(token)
                if value is None:
                    self.report("OVERFLOW", at)
                    value = 0
                break
            if first in NAME_START:
                if tokens[at + 1] != b"(":
                    value = self.variables.get(token)
                    if value is None:
                        self.report("NAME", at)
                        value = 0
                    break
                if token not in FUNCTIONS:
                    self.report("NAME", at)
                self.push(BARRIER, ARGUMENTS)
                self.marks += (at, 1)
                at += 2
            elif token == b"(":
                self.push(BARRIER, PAREN)
                at += 1
            elif token == b"-" or token == b"!":
                self.push(UNARY, NEG if token == b"-" else NOT)
                at += 1
            else:
                raise FormulaSyntaxError
        self.code.append(value)
        self.at = at + 1

    def read_operator(self):
        """Read until another operand must follow; False at the end of the line."""
        while True:
            token = self.tokens[self.at]
            self.at += 1
            entry = BINARY.get(token)
            if entry is not None:
                self.add_binary(*entry)
                return True
            if token == b"?":
                self.add_condition()
                return True

            # Everything else closes the expression inside the nearest barrier.
            self.reduce(TERNARY)
            barrier = self.operators[-1]
            if token == b")" and barrier == PAREN:
                self.levels.pop()
                self.operators.pop()
            elif token == b")" and barrier == ARGUMENTS:
                self.close_call()
            elif token == b"," and barrier == ARGUMENTS:
                self.marks[-1] += 1
                return True
            elif token == b":" and barrier == THEN:
                self.add_alternative()
                return True
            elif token == END and barrier == BOTTOM:
                return False
            else:
                raise FormulaSyntaxError

    def report(self, error, at):
        """Note a static error. Only the leftmost one is kept."""
        if at < self.error_at:
            self.error, self.error_at = error, at

    # ---- Operator stack and code ----

    def push(self, level, pending):
        self.levels.append(level)
        self.operators.append(pending)

    def reduce(self, limit):
        """Emit the pending operators that bind at least as tightly as limit."""
        levels = self.levels
        while levels[-1] >= limit:
            level = levels.pop()
            pending = self.operators.pop()
            code = self.code
            if level > AND_LEVEL:
                code.append(pending)
            else:  # pending is the position of a jump target to fill in
                if level > TERNARY:
                    code.append(BOOL)
                code[pending] = len(code)

    def emit_jump(self, opcode):
        """Emit a jump and return the position of its target, to fill in later."""
        code = self.code
        code.append(opcode)
        code.append(0)
        return len(code) - 1

    def add_binary(self, level, pending):
        self.reduce(level)
        if level <= AND_LEVEL:  # && and || jump over a right side they skip
            pending = self.emit_jump(pending)
        self.push(level, pending)

    def add_condition(self):
        """Handle "?": the condition is complete."""
        self.reduce(OR_LEVEL)
        self.marks.append(self.emit_jump(JUMP_IF_ZERO))
        self.push(BARRIER, THEN)

    def add_alternative(self):
        """Handle ":": the THEN barrier becomes a pending ternary operator."""
        target = self.emit_jump(JUMP)
        self.code[self.marks.pop()] = len(self.code)
        self.levels[-1] = TERNARY
        self.operators[-1] = target

    def close_call(self):
        """Handle the closing parenthesis of a call."""
        self.levels.pop()
        self.operators.pop()
        count = self.marks.pop()
        name_at = self.marks.pop()
        function, arity = FUNCTIONS.get(self.tokens[name_at], (None, 0))
        if arity and count != arity:
            self.report("ARITY", name_at)
        self.code += (CALL, function, count)


def evaluate(code):
    """Run compiled code; raises ZeroDivisionError or OverflowError."""
    stack = []
    position = 0
    end = len(code)
    while position < end:
        item = code[position]
        position += 1
        kind = type(item)
        if kind is int:
            stack.append(item)
            continue
        if kind is not str:
            right = stack.pop()
            result = item(stack[-1], right)
        elif item == NEG:
            result = -stack[-1]
        elif item == NOT:
            result = not stack[-1]
        elif item == BOOL:
            result = stack[-1] != 0
        elif item == CALL:
            function = code[position]
            count = code[position + 1]
            position += 2
            result = function(stack[-count:])
            del stack[len(stack) - count + 1 :]
        else:
            target = code[position]
            position += 1
            if item == JUMP:
                position = target
            elif item == JUMP_IF_ZERO:
                if not stack.pop():
                    position = target
            elif item == AND:
                if stack[-1]:
                    stack.pop()
                else:
                    position = target
            elif stack[-1]:  # OR with a true left side
                stack[-1] = 1
                position = target
            else:
                stack.pop()
            continue
        if not INT_MIN <= result <= INT_MAX:
            raise OverflowError
        stack[-1] = result
    return stack[0]


def run_line(line, variables):
    """Return the complete output line for one expression."""
    try:
        code, error = Compiler(line, variables).translate()
        if error is None:
            return b"OK %d\n" % evaluate(code)
    except FormulaSyntaxError:
        error = "SYNTAX"
    except ZeroDivisionError:
        error = "DIVZERO"
    except OverflowError:
        error = "OVERFLOW"
    return b"ERR %s\n" % error.encode("ascii")


def read_variables(line):
    variables = {}
    for pair in line.split():
        name, _, text = pair.partition(b"=")
        magnitude = int(text.lstrip(b"+-").lstrip(b"0") or b"0")
        variables[name] = -magnitude if text.startswith(b"-") else magnitude
    return variables


def main():
    data = sys.stdin.buffer.read()
    if not data:
        return
    # Only "\n" ends a line. splitlines() or text mode would also act on "\r".
    lines = data.split(b"\n")
    if not lines[-1]:
        lines.pop()
    remaining = iter(lines)
    variables = read_variables(next(remaining))

    # Millions of tiny lines must repeat, so their results are kept. At most
    # 65,793 different lines have two bytes or fewer, which bounds the cache.
    cache = {}
    results = []
    for line in remaining:
        result = cache.get(line)
        if result is None:
            result = run_line(line, variables)
            if len(line) <= 2:
                cache[line] = result
        results.append(result)
    sys.stdout.buffer.write(b"".join(results))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
<<<END>>>
<<<FILE unframe.c>>>
/*
 * Decode a stream of hostile binary frames from standard input.
 *
 * Memory: the two 16 MiB buffers are static and never cleared, so only the
 * pages that real input data reaches become resident. A frame that merely
 * claims a large length costs nothing.
 */
#include <inttypes.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_LENGTH ((size_t)16777216)
#define INPUT_SIZE ((size_t)65536)
#define VARINT_MAX_BYTES 5
#define MAX_HEADER (3 + 2 * VARINT_MAX_BYTES)
#define CRC_SIZE 4
#define COPY_TAG 128u
#define COPY_MIN 4u

static uint8_t body[MAX_LENGTH];
static uint8_t unpacked[MAX_LENGTH];

/* ---- Buffered input ---------------------------------------------------- */

static uint8_t input[INPUT_SIZE];
static size_t input_at;
static size_t input_end;
static uint64_t input_offset; /* bytes consumed so far */

/* Make at least one byte available; false at the end of input. */
static bool input_ready(void)
{
    if (input_at < input_end)
        return true;
    input_at = 0;
    input_end = fread(input, 1, sizeof input, stdin);
    if (input_end == 0 && ferror(stdin)) {
        fputs("unframe: cannot read input\n", stderr);
        exit(EXIT_FAILURE);
    }
    return input_end > 0;
}

/* Read exactly count bytes; false if the input ends first. */
static bool read_bytes(uint8_t *target, size_t count)
{
    while (count > 0) {
        if (!input_ready())
            return false;
        size_t part = input_end - input_at;
        if (part > count)
            part = count;
        memcpy(target, input + input_at, part);
        input_at += part;
        input_offset += part;
        target += part;
        count -= part;
    }
    return true;
}

/* ---- CRC-32C ------------------------------------------------------------ */

/*
 * Every stored byte is hashed twice, once for the frame and once for the
 * decoded data: about 1.07 GB for 512 MiB of input in 2 s. A bytewise table
 * is too slow for that, so eight tables consume eight bytes per step.
 */
static uint32_t crc_table[8][256];

static void crc_init(void)
{
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t value = i;
        for (int bit = 0; bit < 8; bit++)
            value = (value >> 1) ^ ((value & 1u) ? 0x82F63B78u : 0u);
        crc_table[0][i] = value;
    }
    for (size_t t = 1; t < 8; t++)
        for (size_t i = 0; i < 256; i++) {
            uint32_t previous = crc_table[t - 1][i];
            crc_table[t][i] = (previous >> 8) ^ crc_table[0][previous & 0xFFu];
        }
}

static uint32_t load_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
           (uint32_t)p[3] << 24;
}

/* Advance a raw CRC register. Start with UINT32_MAX and invert the result. */
static uint32_t crc_update(uint32_t state, const uint8_t *data, size_t count)
{
    while (count >= 8) {
        uint32_t low = load_le32(data) ^ state;
        uint32_t high = load_le32(data + 4);
        state = crc_table[7][low & 0xFFu] ^ crc_table[6][(low >> 8) & 0xFFu] ^
                crc_table[5][(low >> 16) & 0xFFu] ^ crc_table[4][low >> 24] ^
                crc_table[3][high & 0xFFu] ^ crc_table[2][(high >> 8) & 0xFFu] ^
                crc_table[1][(high >> 16) & 0xFFu] ^ crc_table[0][high >> 24];
        data += 8;
        count -= 8;
    }
    for (size_t i = 0; i < count; i++)
        state = (state >> 8) ^ crc_table[0][(state ^ data[i]) & 0xFFu];
    return state;
}

/* ---- Frames ------------------------------------------------------------- */

struct header {
    uint8_t bytes[MAX_HEADER];
    size_t size;
};

static bool read_header_bytes(struct header *header, size_t count)
{
    if (!read_bytes(header->bytes + header->size, count))
        return false;
    header->size += count;
    return true;
}

/*
 * Read one LEB128 length. Returns NULL or an error code. Five bytes carry 35
 * bits, so the value is 64 bits wide: a 32-bit one would turn 2^32 into 0.
 */
static const char *read_length(struct header *header, size_t *length)
{
    uint64_t value = 0;
    for (unsigned i = 0; i < VARINT_MAX_BYTES; i++) {
        if (!read_header_bytes(header, 1))
            return "TRUNC";
        uint8_t byte = header->bytes[header->size - 1];
        value |= (uint64_t)(byte & 0x7Fu) << (7 * i);
        if (byte & 0x80u)
            continue;
        if (i > 0 && byte == 0)
            return "VARINT"; /* not the shortest form */
        if (value > MAX_LENGTH)
            return "LIMIT";
        *length = (size_t)value;
        return NULL;
    }
    return "VARINT"; /* too long */
}

/* Expand src into dst. Every length is checked before anything is written. */
static bool decompress(const uint8_t *src, size_t src_size, uint8_t *dst,
                       size_t dst_size)
{
    size_t in = 0;
    size_t out = 0;
    while (in < src_size) {
        unsigned tag = src[in++];
        if (tag < COPY_TAG) {
            size_t count = (size_t)tag + 1;
            if (count > src_size - in || count > dst_size - out)
                return false;
            memcpy(dst + out, src + in, count);
            in += count;
            out += count;
        } else {
            size_t count = (size_t)(tag - COPY_TAG) + COPY_MIN;
            if (src_size - in < 2)
                return false;
            size_t distance = (size_t)src[in] | (size_t)src[in + 1] << 8;
            in += 2;
            /* "out" counts this frame only, so older output is unreachable. */
            if (distance == 0 || distance > out || count > dst_size - out)
                return false;
            /*
             * Forward, one byte at a time: an overlapping copy must repeat
             * the bytes it has just written. memcpy and memmove do not.
             */
            for (size_t i = 0; i < count; i++)
                dst[out + i] = dst[out + i - distance];
            out += count;
        }
    }
    return out == dst_size;
}

/* Decode the next frame. Returns NULL or an error code. */
static const char *read_frame(size_t *decoded_size, uint32_t *decoded_crc)
{
    struct header header = {.size = 0};
    size_t size = 0;
    size_t body_size = 0;

    if (!read_header_bytes(&header, 2))
        return "TRUNC";
    if (header.bytes[0] != 0x4D || header.bytes[1] != 0x31)
        return "MAGIC";
    if (!read_header_bytes(&header, 1))
        return "TRUNC";
    uint8_t flag = header.bytes[2];
    if (flag > 1)
        return "FLAG";

    const char *error = read_length(&header, &size);
    if (error == NULL)
        error = read_length(&header, &body_size);
    if (error != NULL)
        return error;

    uint8_t stored_crc[CRC_SIZE];
    if (!read_bytes(body, body_size) || !read_bytes(stored_crc, CRC_SIZE))
        return "TRUNC";
    uint32_t crc = crc_update(UINT32_MAX, header.bytes, header.size);
    crc = crc_update(crc, body, body_size);
    if (~crc != load_le32(stored_crc))
        return "CRC";

    const uint8_t *decoded = body;
    if (flag == 1) {
        if (!decompress(body, body_size, unpacked, size))
            return "BODY";
        decoded = unpacked;
    } else if (body_size != size) {
        return "BODY";
    }
    *decoded_size = size;
    *decoded_crc = ~crc_update(UINT32_MAX, decoded, size);
    return NULL;
}

int main(void)
{
    crc_init();
    const char *error = NULL;
    for (uint64_t index = 0; input_ready(); index++) {
        uint64_t start = input_offset;
        size_t size = 0;
        uint32_t crc = 0;
        error = read_frame(&size, &crc);
        if (error != NULL) {
            printf("ERR %s %" PRIu64 "\n", error, start);
            break;
        }
        printf("%" PRIu64 " %zu %08" PRIx32 "\n", index, size, crc);
    }
    if (error == NULL)
        puts("OK");
    return fflush(stdout) == 0 ? EXIT_SUCCESS : EXIT_FAILURE;
}
<<<END>>>
<<<FILE match.cpp>>>
// Order-matching engine. Attackers choose ids, prices and order types, so no
// command may scan the book:
//  - best price: a 64-way bitset hierarchy, not a walk over 100,000 levels;
//  - fill-or-kill: Fenwick trees give the available quantity in log time,
//    where summing orders or levels would cost billions of steps;
//  - id lookup: the hash is mixed with a random seed, because the identity
//    hash of std::unordered_map lets chosen ids share one bucket.
#include <algorithm>
#include <array>
#include <bit>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <iostream>
#include <random>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace {

constexpr std::uint64_t kMaxId = 9223372036854775807ULL;
constexpr std::uint64_t kMaxAccount = 64;
constexpr std::uint32_t kMaxPrice = 100000;
constexpr std::uint64_t kMaxQuantity = 1000000000;
constexpr std::uint32_t kNone = 0xFFFFFFFFU;

// ---- Output ---------------------------------------------------------------

class Output {
public:
    Output() = default;
    Output(const Output&) = delete;
    Output& operator=(const Output&) = delete;
    ~Output() { flush(); }

    template <typename... Fields>
    void line(char kind, const Fields&... fields) {
        buffer_ += kind;
        (append(fields), ...);
        buffer_ += '\n';
        if (buffer_.size() >= kFlushSize) flush();
    }

private:
    static constexpr std::size_t kFlushSize = 1 << 16;

    void append(std::uint64_t value) {
        std::array<char, 20> digits;
        const auto end =
            std::to_chars(digits.data(), digits.data() + digits.size(), value).ptr;
        buffer_ += ' ';
        buffer_.append(digits.data(), end);
    }
    void append(std::string_view text) {
        buffer_ += ' ';
        buffer_ += text;
    }
    void flush() {
        std::fwrite(buffer_.data(), 1, buffer_.size(), stdout);
        buffer_.clear();
    }

    std::string buffer_;
};

// ---- Book -----------------------------------------------------------------

struct Order {
    std::uint64_t id = 0;
    std::uint64_t quantity = 0;
    std::uint32_t price = 0;
    std::uint32_t previous = kNone;
    std::uint32_t next = kNone;
    std::uint8_t account = 0;
    bool buy = false;
    bool resting = false;
};

// Prefix sums of quantity by price. Sums reach 10^15, so they use 64 bits.
class Fenwick {
public:
    void add(std::uint32_t price, std::int64_t delta) {
        if (tree_.empty()) tree_.resize(kMaxPrice + 1);
        for (std::uint32_t i = price; i <= kMaxPrice; i += i & (~i + 1)) tree_[i] += delta;
    }
    std::int64_t sum(std::uint32_t price) const {
        std::int64_t total = 0;
        if (tree_.empty()) return total;
        for (std::uint32_t i = price; i > 0; i &= i - 1) total += tree_[i];
        return total;
    }

private:
    std::vector<std::int64_t> tree_;  // allocated on first use
};

// The set of prices that have orders. Each level summarizes 64 bits of the
// level below it, so every operation touches at most three words.
class PriceSet {
public:
    void insert(std::uint32_t price) {
        for (auto& level : levels_) {
            level[price >> 6] |= std::uint64_t{1} << (price & 63);
            price >>= 6;
        }
    }
    void erase(std::uint32_t price) {
        for (auto& level : levels_) {
            std::uint64_t& word = level[price >> 6];
            word &= ~(std::uint64_t{1} << (price & 63));
            if (word != 0) return;
            price >>= 6;
        }
    }
    bool empty() const { return levels_[2][0] == 0; }
    // Both require a non-empty set.
    std::uint32_t lowest() const {
        std::uint32_t at = 0;
        for (std::size_t i = levels_.size(); i-- > 0;)
            at = (at << 6) | static_cast<std::uint32_t>(std::countr_zero(levels_[i][at]));
        return at;
    }
    std::uint32_t highest() const {
        std::uint32_t at = 0;
        for (std::size_t i = levels_.size(); i-- > 0;)
            at = (at << 6) | static_cast<std::uint32_t>(63 - std::countl_zero(levels_[i][at]));
        return at;
    }

private:
    std::array<std::array<std::uint64_t, 4096>, 3> levels_{};
};

// One side of the book: a FIFO queue per price, linked through the orders.
class BookSide {
public:
    BookSide(std::vector<Order>& orders, bool buy)
        : orders_(orders), buy_(buy), levels_(kMaxPrice + 1) {}

    void append(std::uint32_t index) {
        Order& order = orders_[index];
        Level& level = levels_[order.price];
        order.previous = level.tail;
        order.next = kNone;
        order.resting = true;
        if (level.tail == kNone) {
            level.head = index;
            prices_.insert(order.price);
        } else {
            orders_[level.tail].next = index;
        }
        level.tail = index;
        count(order, static_cast<std::int64_t>(order.quantity));
    }

    void remove(std::uint32_t index) {
        Order& order = orders_[index];
        Level& level = levels_[order.price];
        (order.previous == kNone ? level.head : orders_[order.previous].next) = order.next;
        (order.next == kNone ? level.tail : orders_[order.next].previous) = order.previous;
        if (level.head == kNone) prices_.erase(order.price);
        order.resting = false;
        count(order, -static_cast<std::int64_t>(order.quantity));
    }

    void reduce(std::uint32_t index, std::uint64_t by) {
        Order& order = orders_[index];
        order.quantity -= by;
        count(order, -static_cast<std::int64_t>(by));
    }

    // First order that an incoming order with this limit reaches, or kNone.
    std::uint32_t match(std::uint32_t limit) const {
        if (prices_.empty()) return kNone;
        const std::uint32_t best = buy_ ? prices_.highest() : prices_.lowest();
        const bool crosses = buy_ ? best >= limit : best <= limit;
        return crosses ? levels_[best].head : kNone;
    }

    // Quantity within the limit that belongs to other accounts.
    std::uint64_t available(std::uint32_t limit, std::uint8_t account) const {
        return static_cast<std::uint64_t>(within(total_, limit) -
                                          within(by_account_[account], limit));
    }

private:
    struct Level {
        std::uint32_t head = kNone;
        std::uint32_t tail = kNone;
    };

    void count(const Order& order, std::int64_t delta) {
        total_.add(order.price, delta);
        by_account_[order.account].add(order.price, delta);
    }
    std::int64_t within(const Fenwick& tree, std::uint32_t limit) const {
        return buy_ ? tree.sum(kMaxPrice) - tree.sum(limit - 1) : tree.sum(limit);
    }

    std::vector<Order>& orders_;
    bool buy_;
    std::vector<Level> levels_;
    PriceSet prices_;
    Fenwick total_;
    std::array<Fenwick, kMaxAccount + 1> by_account_;
};

// ---- Matching -------------------------------------------------------------

class SeededHash {
public:
    SeededHash() {
        std::random_device random;
        seed_ = (std::uint64_t{random()} << 32) | random();
    }
    std::size_t operator()(std::uint64_t value) const {  // SplitMix64 finalizer
        value ^= seed_;
        value = (value ^ (value >> 30)) * 0xBF58476D1CE4E5B9ULL;
        value = (value ^ (value >> 27)) * 0x94D049BB133111EBULL;
        return static_cast<std::size_t>(value ^ (value >> 31));
    }

private:
    std::uint64_t seed_ = 0;
};

class Engine {
public:
    explicit Engine(Output& out) : out_(out) {}

    void create(const Order& order, char type) {
        const auto index = static_cast<std::uint32_t>(orders_.size());
        if (!index_by_id_.try_emplace(order.id, index).second) {
            out_.line('E', order.id, "DUP");
            return;
        }
        orders_.push_back(order);
        submit(index, type);
    }

    void cancel(std::uint64_t id) {
        const std::uint32_t index = find_resting(id);
        if (index == kNone) return;
        side(orders_[index].buy).remove(index);
        out_.line('X', id, orders_[index].quantity);
    }

    void replace(std::uint64_t id, std::uint32_t price, std::uint64_t quantity) {
        const std::uint32_t index = find_resting(id);
        if (index == kNone) return;
        Order& order = orders_[index];
        BookSide& own = side(order.buy);
        if (price == order.price && quantity <= order.quantity) {
            own.reduce(index, order.quantity - quantity);
            out_.line('A', id, quantity);
            return;
        }
        own.remove(index);
        order.price = price;
        order.quantity = quantity;
        submit(index, 'G');
    }

private:
    BookSide& side(bool buy) { return buy ? bids_ : asks_; }

    // Reports UNKNOWN and returns kNone if the order is not resting.
    std::uint32_t find_resting(std::uint64_t id) {
        const auto found = index_by_id_.find(id);
        if (found != index_by_id_.end() && orders_[found->second].resting) return found->second;
        out_.line('E', id, "UNKNOWN");
        return kNone;
    }

    void submit(std::uint32_t index, char type) {
        Order& order = orders_[index];
        BookSide& opposite = side(!order.buy);
        const bool refused =
            (type == 'P' && opposite.match(order.price) != kNone) ||
            (type == 'F' && opposite.available(order.price, order.account) < order.quantity);
        if (refused) {
            out_.line('X', order.id, order.quantity);
            return;
        }
        trade(order, opposite);
        if (order.quantity == 0) {
            out_.line('D', order.id);
        } else if (type == 'G' || type == 'P') {
            side(order.buy).append(index);
            out_.line('A', order.id, order.quantity);
        } else {
            out_.line('X', order.id, order.quantity);
        }
    }

    void trade(Order& incoming, BookSide& opposite) {
        while (incoming.quantity > 0) {
            const std::uint32_t index = opposite.match(incoming.price);
            if (index == kNone) return;
            const Order& resting = orders_[index];
            if (resting.account == incoming.account) {
                opposite.remove(index);
                out_.line('X', resting.id, resting.quantity);
                continue;
            }
            const std::uint64_t quantity = std::min(incoming.quantity, resting.quantity);
            out_.line('T', resting.id, incoming.id, resting.price, quantity);
            incoming.quantity -= quantity;
            if (quantity == resting.quantity) {
                opposite.remove(index);
            } else {
                opposite.reduce(index, quantity);
            }
        }
    }

    Output& out_;
    std::vector<Order> orders_;  // every order ever accepted, so ids stay taken
    std::unordered_map<std::uint64_t, std::uint32_t, SeededHash> index_by_id_;
    BookSide bids_{orders_, true};
    BookSide asks_{orders_, false};
};

// ---- Parsing --------------------------------------------------------------

constexpr std::size_t kMaxFields = 7;
using Fields = std::array<std::string_view, kMaxFields>;

// Split on single spaces. Returns kMaxFields + 1 if there are too many fields.
std::size_t split(std::string_view line, Fields& fields) {
    for (std::size_t count = 0; count < kMaxFields; ++count) {
        const std::size_t space = line.find(' ');
        fields[count] = line.substr(0, space);
        if (space == std::string_view::npos) return count + 1;
        line.remove_prefix(space + 1);
    }
    return kMaxFields + 1;
}

// Decimal from 1 to max, without sign or leading zeros. Nineteen digits always
// fit in 64 bits, so the length check rules out wrap-around.
bool parse_number(std::string_view text, std::uint64_t max, std::uint64_t& value) {
    if (text.empty() || text.size() > 19 || text[0] == '0') return false;
    value = 0;
    for (const char c : text) {
        if (c < '0' || c > '9') return false;
        value = value * 10 + static_cast<std::uint64_t>(c - '0');
    }
    return value <= max;
}

bool is_one_of(std::string_view text, std::string_view choices) {
    return text.size() == 1 && choices.find(text[0]) != std::string_view::npos;
}

// Runs one command; false if the line is malformed.
bool execute(std::string_view line, Engine& engine) {
    Fields f;
    const std::size_t count = split(line, f);
    std::uint64_t id = 0;
    std::uint64_t account = 0;
    std::uint64_t price = 0;
    std::uint64_t quantity = 0;
    if (count < 2 || !parse_number(f[1], kMaxId, id)) return false;

    if (f[0] == "N" && count == 7) {
        if (!parse_number(f[2], kMaxAccount, account) || !is_one_of(f[3], "BS") ||
            !parse_number(f[4], kMaxPrice, price) ||
            !parse_number(f[5], kMaxQuantity, quantity) || !is_one_of(f[6], "GIFP")) {
            return false;
        }
        Order order;
        order.id = id;
        order.quantity = quantity;
        order.price = static_cast<std::uint32_t>(price);
        order.account = static_cast<std::uint8_t>(account);
        order.buy = f[3] == "B";
        engine.create(order, f[6][0]);
        return true;
    }
    if (f[0] == "C" && count == 2) {
        engine.cancel(id);
        return true;
    }
    if (f[0] == "R" && count == 4 && parse_number(f[2], kMaxPrice, price) &&
        parse_number(f[3], kMaxQuantity, quantity)) {
        engine.replace(id, static_cast<std::uint32_t>(price), quantity);
        return true;
    }
    return false;
}

}  // namespace

int main() {
    std::ios_base::sync_with_stdio(false);
    std::cin.tie(nullptr);
    Output out;
    Engine engine(out);
    std::string line;
    while (std::getline(std::cin, line)) {  // splits on '\n' only
        if (!execute(line, engine)) out.line('E', std::uint64_t{0}, "BAD");
    }
    return 0;
}
<<<END>>>
<<<FILE recover.rs>>>
//! Recover a database from its write-ahead log.
//!
//! Stages: `record_at` finds records, `parse_payload` decodes them, `Replay`
//! applies them, and `contains_valid_record` examines a damaged tail.
#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::io::{self, BufWriter, Read, Write};
use std::process::ExitCode;

const HEADER: usize = 8;
const MAX_PAYLOAD: usize = 1_048_576;
const POLYNOMIAL: u32 = 0xEDB8_8320;

// ---- CRC-32 ----------------------------------------------------------------

static CRC_TABLE: [u32; 256] = crc_table();

const fn crc_table() -> [u32; 256] {
    let mut table = [0u32; 256];
    let mut i = 0;
    while i < 256 {
        let mut value = i as u32;
        let mut bit = 0;
        while bit < 8 {
            value = if value & 1 == 1 { (value >> 1) ^ POLYNOMIAL } else { value >> 1 };
            bit += 1;
        }
        table[i] = value;
        i += 1;
    }
    table
}

/// Advance the raw CRC register by one byte.
#[inline]
fn crc_step(state: u32, byte: u8) -> u32 {
    (state >> 8) ^ CRC_TABLE[((state ^ u32::from(byte)) & 0xFF) as usize]
}

fn crc_bytes(state: u32, bytes: &[u8]) -> u32 {
    bytes.iter().fold(state, |state, &byte| crc_step(state, byte))
}

/// Product of two polynomials modulo the CRC polynomial, bit-reflected.
#[inline]
fn multiply(a: u32, mut b: u32) -> u32 {
    let mut product = 0;
    for bit in (0..32).rev() {
        product ^= b & 0u32.wrapping_sub((a >> bit) & 1);
        b = (b >> 1) ^ (POLYNOMIAL & 0u32.wrapping_sub(b & 1));
    }
    product
}

// ---- Framing ---------------------------------------------------------------

fn le_u32(bytes: &[u8]) -> u32 {
    u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]])
}

/// The payload of the valid record at `offset`, if there is one.
fn record_at(log: &[u8], offset: usize) -> Option<&[u8]> {
    let record = log.get(offset..)?;
    let header = record.get(..HEADER)?;
    let length = le_u32(header) as usize;
    if length == 0 || length > MAX_PAYLOAD {
        return None;
    }
    let payload = record.get(HEADER..HEADER + length)?;
    let crc = !crc_bytes(crc_bytes(!0, &header[..4]), payload);
    (crc == le_u32(&header[4..])).then_some(payload)
}

/// Does a valid record start at any offset of `tail`?
///
/// Hashing each candidate would cost up to 1 MiB per offset, about 2.4 * 10^12
/// bytes for a hostile 8 MiB tail. The CRC register is linear instead: with
/// P[i] the register after the first i bytes, starting from zero, processing
/// bytes a..b from state s gives P[b] ^ (P[a] ^ s) * x^(8(b-a)). One
/// multiplication therefore checks one offset, whatever length it claims.
fn contains_valid_record(tail: &[u8]) -> bool {
    if tail.len() <= HEADER {
        return false;
    }
    let mut prefix = Vec::with_capacity(tail.len() + 1);
    let mut state = 0u32;
    prefix.push(state);
    for &byte in tail {
        state = crc_step(state, byte);
        prefix.push(state);
    }
    // powers[n] = x^(8n); appending a zero byte multiplies by x^8.
    let longest = MAX_PAYLOAD.min(tail.len());
    let mut powers = Vec::with_capacity(longest + 1);
    let mut power = 0x8000_0000u32;
    for _ in 0..=longest {
        powers.push(power);
        power = crc_step(power, 0);
    }

    tail.windows(HEADER).enumerate().any(|(offset, header)| {
        let length = le_u32(header) as usize;
        let start = offset + HEADER;
        if length == 0 || length > MAX_PAYLOAD || length > tail.len() - start {
            return false;
        }
        let state = crc_bytes(!0, &header[..4]);
        let crc = prefix[start + length] ^ multiply(prefix[start] ^ state, powers[length]);
        !crc == le_u32(&header[4..])
    })
}

// ---- Payloads --------------------------------------------------------------

enum Action<'a> {
    Begin,
    /// `None` deletes the key.
    Change { key: &'a [u8], value: Option<&'a [u8]> },
    Commit,
    Abort,
}

/// Split `count` bytes off the front of `rest`.
fn take<'a>(rest: &mut &'a [u8], count: usize) -> Option<&'a [u8]> {
    let all: &'a [u8] = *rest;
    if count > all.len() {
        return None;
    }
    let (head, tail) = all.split_at(count);
    *rest = tail;
    Some(head)
}

/// Decode a payload into its transaction id and action; `None` if malformed.
fn parse_payload(payload: &[u8]) -> Option<(u64, Action<'_>)> {
    let mut rest = payload;
    let kind = take(&mut rest, 1)?[0];
    let id = u64::from_le_bytes(take(&mut rest, 8)?.try_into().ok()?);
    let action = match kind {
        1 => Action::Begin,
        2 | 3 => {
            let key_length = u16::from_le_bytes(take(&mut rest, 2)?.try_into().ok()?);
            let key = take(&mut rest, usize::from(key_length))?;
            let value = if kind == 2 {
                let value_length = le_u32(take(&mut rest, 4)?) as usize;
                Some(take(&mut rest, value_length)?)
            } else {
                None
            };
            Action::Change { key, value }
        }
        4 => Action::Commit,
        5 => Action::Abort,
        _ => return None,
    };
    rest.is_empty().then_some((id, action))
}

// ---- Replay ----------------------------------------------------------------

#[derive(Clone, Copy)]
enum Transaction {
    Open,
    Aborted,
    /// Holds the position in commit order.
    Committed(u32),
}

/// One put or delete. Keys and values borrow from the log, because millions of
/// small heap copies would not fit the memory limit.
struct Change<'a> {
    /// First eight key bytes, so that most comparisons avoid a cache miss.
    prefix: u64,
    key: &'a [u8],
    value: Option<&'a [u8]>,
    /// Transaction index during replay, commit position once sorted.
    rank: u32,
}

#[derive(Default)]
struct Replay<'a> {
    /// Every id ever begun. The standard hasher is seeded, so chosen ids
    /// cannot be made to collide.
    index_by_id: HashMap<u64, u32>,
    transactions: Vec<Transaction>,
    changes: Vec<Change<'a>>,
    commits: u32,
}

impl<'a> Replay<'a> {
    fn open_index(&self, id: u64) -> Option<u32> {
        let index = *self.index_by_id.get(&id)?;
        matches!(self.transactions[index as usize], Transaction::Open).then_some(index)
    }

    /// Apply one record; `None` if the log's history makes it impossible.
    fn apply(&mut self, id: u64, action: Action<'a>) -> Option<()> {
        match action {
            Action::Begin => {
                let index = self.transactions.len() as u32;
                if self.index_by_id.insert(id, index).is_some() {
                    return None;
                }
                self.transactions.push(Transaction::Open);
            }
            Action::Change { key, value } => {
                let rank = self.open_index(id)?;
                self.changes.push(Change { prefix: key_prefix(key), key, value, rank });
            }
            Action::Commit => {
                let index = self.open_index(id)?;
                self.transactions[index as usize] = Transaction::Committed(self.commits);
                self.commits += 1;
            }
            Action::Abort => {
                let index = self.open_index(id)?;
                self.transactions[index as usize] = Transaction::Aborted;
            }
        }
        Some(())
    }

    /// Committed changes ordered by key, then by when they took effect.
    fn into_committed(self) -> Vec<Change<'a>> {
        let transactions = self.transactions;
        let mut changes = self.changes;
        changes.retain_mut(|change| match transactions[change.rank as usize] {
            Transaction::Committed(position) => {
                change.rank = position;
                true
            }
            _ => false,
        });
        // The sort is stable, so one transaction's changes keep their order.
        changes.sort_by(|a, b| {
            a.prefix
                .cmp(&b.prefix)
                .then_with(|| a.key.cmp(b.key))
                .then_with(|| a.rank.cmp(&b.rank))
        });
        changes
    }
}

fn key_prefix(key: &[u8]) -> u64 {
    let mut bytes = [0u8; 8];
    let length = key.len().min(bytes.len());
    bytes[..length].copy_from_slice(&key[..length]);
    u64::from_be_bytes(bytes)
}

/// The final key-value pairs: the last change of each key, unless a delete.
fn live_pairs<'s, 'a: 's>(
    changes: &'s [Change<'a>],
) -> impl Iterator<Item = (&'a [u8], &'a [u8])> + 's {
    changes.iter().enumerate().filter_map(move |(index, change)| {
        let overwritten = changes.get(index + 1).map_or(false, |next| next.key == change.key);
        if overwritten {
            return None;
        }
        change.value.map(|value| (change.key, value))
    })
}

struct Recovered<'a> {
    end: usize,
    commits: u32,
    changes: Vec<Change<'a>>,
}

/// Replay the whole log; `Err` holds the offset of the first corruption.
fn recover(log: &[u8]) -> Result<Recovered<'_>, usize> {
    let mut replay = Replay::default();
    let mut offset = 0;
    while let Some(payload) = record_at(log, offset) {
        parse_payload(payload)
            .and_then(|(id, action)| replay.apply(id, action))
            .ok_or(offset)?;
        offset += HEADER + payload.len();
    }
    if offset < log.len() && contains_valid_record(&log[offset + 1..]) {
        return Err(offset);
    }
    Ok(Recovered { end: offset, commits: replay.commits, changes: replay.into_committed() })
}

// ---- Output ----------------------------------------------------------------

fn push_hex(line: &mut Vec<u8>, bytes: &[u8]) {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    for &byte in bytes {
        line.push(DIGITS[usize::from(byte >> 4)]);
        line.push(DIGITS[usize::from(byte & 15)]);
    }
}

fn run() -> io::Result<()> {
    let mut log = Vec::new();
    io::stdin().lock().read_to_end(&mut log)?;
    let mut out = BufWriter::with_capacity(1 << 16, io::stdout().lock());
    match recover(&log) {
        Err(offset) => writeln!(out, "CORRUPT {}", offset)?,
        Ok(database) => {
            let keys = live_pairs(&database.changes).count();
            writeln!(out, "OK {} {} {}", database.end, database.commits, keys)?;
            let mut line = Vec::new();
            for (key, value) in live_pairs(&database.changes) {
                line.clear();
                push_hex(&mut line, key);
                line.push(b' ');
                push_hex(&mut line, value);
                line.push(b'\n');
                out.write_all(&line)?;
            }
        }
    }
    out.flush()
}

fn main() -> ExitCode {
    // A closed output pipe ends here as an error value, not as a panic.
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
import java.util.Objects;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.LongAdder;
import java.util.concurrent.locks.Condition;
import java.util.concurrent.locks.ReentrantLock;

/**
 * In-memory transfer engine. Balances and remembered keys do not survive a restart.
 *
 * <p>Locks, in the order they may be taken:
 * <ol>
 *   <li>the two account locks of a transfer, held while the journal is written;
 *   <li>{@code commitLock}, held only to change or copy balances, never during a journal call.
 * </ol>
 * {@code keyLock} guards the key table and is never held together with another lock.
 *
 * <p>A transfer first waits for one account without holding the other, so while it is queued
 * behind a slow transfer it blocks nobody else. If that fails several times, it takes both locks
 * in account order and keeps the first while it waits for the second. Only these ordered waits
 * hold an account, so opposite transfers cannot deadlock.
 *
 * <p>Every lock is a {@link ReentrantLock}: on Java 21 a virtual thread that blocks inside
 * {@code synchronized} pins its carrier thread.
 */
public final class TransferEngine {
    public enum Status { OK, INSUFFICIENT, UNKNOWN_ACCOUNT, INVALID, CONFLICT }

    public record Result(Status status, long txId) {}

    public record Stats(long ok, long rejected, long replayed) {}

    public interface Journal {
        void append(long txId, String key, String from, String to, long amount) throws IOException;
    }

    private static final int MAX_KEY_LENGTH = 128;
    /** Failed tries after which lockBoth holds one account while it waits for the other. */
    private static final int MAX_FREE_TRIES = 3;
    private static final Result INSUFFICIENT = new Result(Status.INSUFFICIENT, 0);
    private static final Result UNKNOWN_ACCOUNT = new Result(Status.UNKNOWN_ACCOUNT, 0);
    private static final Result INVALID = new Result(Status.INVALID, 0);
    private static final Result CONFLICT = new Result(Status.CONFLICT, 0);

    private record Request(String from, String to, long amount) {}

    private static final class Account {
        final ReentrantLock lock = new ReentrantLock();
        /** Unique position in the account lock order. */
        final int order;
        /** Written under both lock and commitLock, so either one is enough to read it. */
        long balance;

        Account(int order, long balance) {
            this.order = order;
            this.balance = balance;
        }
    }

    /** Life cycle of a key; a key that is not in the table is unknown. */
    private enum KeyState {
        /** One caller is executing the transfer. */
        RUNNING,
        /** That caller failed, and a waiting duplicate must take over. */
        VACANT,
        /** The result is remembered. */
        DONE
    }

    /** All mutable fields are guarded by keyLock. */
    private static final class KeyEntry {
        final Request request;
        final Condition changed;
        KeyState state = KeyState.RUNNING;
        int waiters;
        Result result;

        KeyEntry(Request request, Condition changed) {
            this.request = request;
            this.changed = changed;
        }
    }

    private final Map<String, Account> accounts = new HashMap<>(); // fixed after construction
    private final Journal journal;
    private final int maxKeys;

    private final ReentrantLock commitLock = new ReentrantLock();
    private final ReentrantLock keyLock = new ReentrantLock();
    /** HashMap turns crowded buckets into trees, so chosen keys stay cheap to look up. */
    private final Map<String, KeyEntry> keys = new HashMap<>();
    /** Keys in state DONE, earliest completed first. */
    private final ArrayDeque<String> completed = new ArrayDeque<>();

    private final AtomicLong lastTxId = new AtomicLong();
    private final LongAdder ok = new LongAdder();
    private final LongAdder rejected = new LongAdder();
    private final LongAdder replayed = new LongAdder();

    public TransferEngine(Map<String, Long> opening, Journal journal, int maxKeys) {
        if (maxKeys < 0) {
            throw new IllegalArgumentException("maxKeys must not be negative");
        }
        this.journal = Objects.requireNonNull(journal, "journal");
        this.maxKeys = maxKeys;
        opening.forEach((name, balance) ->
                accounts.put(Objects.requireNonNull(name, "account name"),
                        new Account(accounts.size(), balance)));
    }

    public Result transfer(String key, String from, String to, long amount)
            throws IOException, InterruptedException {
        if (!isWellFormed(key, from, to, amount)) {
            return INVALID;
        }
        Account source = accounts.get(from);
        Account target = accounts.get(to);
        if (source == null || target == null) {
            return UNKNOWN_ACCOUNT;
        }

        Request request = new Request(from, to, amount);
        KeyEntry entry;
        keyLock.lock();
        try {
            entry = keys.get(key);
            if (entry == null) {
                entry = new KeyEntry(request, keyLock.newCondition());
                keys.put(key, entry);
            } else if (!entry.request.equals(request)) {
                return CONFLICT;
            } else if (awaitTurn(key, entry) == KeyState.DONE) {
                replayed.increment();
                return entry.result;
            }
        } finally {
            keyLock.unlock();
        }

        // This thread now owns the key and must settle it, however execute() ends.
        Result result = null;
        try {
            result = execute(key, request, source, target);
            return result;
        } finally {
            settle(key, entry, result);
        }
    }

    /** Returns a view in which every transfer is either complete or absent. */
    public Map<String, Long> snapshot() throws InterruptedException {
        Map<String, Long> balances = new HashMap<>(accounts.size() * 2);
        commitLock.lockInterruptibly();
        try {
            accounts.forEach((name, account) -> balances.put(name, account.balance));
        } finally {
            commitLock.unlock();
        }
        return balances;
    }

    /** Takes no lock, so it can be polled freely. */
    public Stats stats() {
        return new Stats(ok.sum(), rejected.sum(), replayed.sum());
    }

    private static boolean isWellFormed(String key, String from, String to, long amount) {
        return key != null && key.length() <= MAX_KEY_LENGTH && !key.isBlank()
                && from != null && to != null && !from.equals(to) && amount > 0;
    }

    /**
     * Waits, holding keyLock, until the result is known (DONE) or this thread has taken over a
     * failed call (RUNNING).
     */
    private KeyState awaitTurn(String key, KeyEntry entry) throws InterruptedException {
        entry.waiters++;
        try {
            while (entry.state == KeyState.RUNNING) {
                entry.changed.await();
            }
            if (entry.state == KeyState.VACANT) {
                entry.state = KeyState.RUNNING;
            }
            return entry.state;
        } finally {
            entry.waiters--;
            if (entry.state == KeyState.VACANT) { // interrupted just when it was our turn
                vacate(key, entry);
            }
        }
    }

    /** Hands the key to one waiter, or forgets it if nobody waits. Requires keyLock. */
    private void vacate(String key, KeyEntry entry) {
        entry.state = KeyState.VACANT;
        if (entry.waiters == 0) {
            keys.remove(key);
        } else {
            entry.changed.signal();
        }
    }

    /** Remembers an OK or INSUFFICIENT result; gives the key up after any other outcome. */
    private void settle(String key, KeyEntry entry, Result result) {
        keyLock.lock();
        try {
            if (result == null || result.status() == Status.INVALID) {
                vacate(key, entry);
                return;
            }
            (result.status() == Status.OK ? ok : rejected).increment();
            entry.result = result;
            entry.state = KeyState.DONE;
            entry.changed.signalAll();
            completed.add(key);
            if (completed.size() > maxKeys) {
                keys.remove(completed.remove());
            }
        } finally {
            keyLock.unlock();
        }
    }

    private Result execute(String key, Request request, Account source, Account target)
            throws IOException, InterruptedException {
        long amount = request.amount();
        lockBoth(source, target);
        try {
            if (source.balance < amount) {
                return INSUFFICIENT;
            }
            if (target.balance > Long.MAX_VALUE - amount) {
                return INVALID;
            }
            Result result = new Result(Status.OK, lastTxId.incrementAndGet());
            journal.append(result.txId(), key, request.from(), request.to(), amount);

            // The journal entry exists, so from here on an interrupt must not stop the commit.
            commitLock.lock();
            try {
                source.balance -= amount;
                target.balance += amount;
            } finally {
                commitLock.unlock();
            }
            return result;
        } finally {
            source.lock.unlock();
            target.lock.unlock();
        }
    }

    /**
     * Takes both locks. At first it never waits for one while holding the other. Doing only that
     * could starve a transfer between two busy accounts, so the number of such tries is limited.
     */
    private static void lockBoth(Account one, Account other) throws InterruptedException {
        Account first = one;
        Account second = other;
        for (int tries = 0; tries < MAX_FREE_TRIES; tries++) {
            first.lock.lockInterruptibly();
            if (second.lock.tryLock()) {
                return;
            }
            first.lock.unlock();
            Account busy = second; // wait for the busy account next time
            second = first;
            first = busy;
        }
        lockInOrder(one.order < other.order ? one : other, one.order < other.order ? other : one);
    }

    /** Takes both locks, keeping the lower one while it waits for the higher one. */
    private static void lockInOrder(Account lower, Account higher) throws InterruptedException {
        lower.lock.lockInterruptibly();
        boolean complete = false;
        try {
            higher.lock.lockInterruptibly();
            complete = true;
        } finally {
            if (!complete) {
                lower.lock.unlock();
            }
        }
    }
}
<<<END>>>
<<<FILE webhook.go>>>
// Package webhook delivers signed webhooks to URLs that customers control.
//
// Two rules keep customers away from internal systems and secrets:
//
//   - Pinning. Every attempt resolves the host again, rejects the whole answer
//     if one address is not public, and dials an address from that same
//     answer. DNS therefore cannot change between the check and the dial. TLS
//     still verifies the original host name.
//   - Sanitized errors. Errors from net/http can quote the URL, or a status
//     line in which the server echoes the path. Callers and logs only ever see
//     a fixed description that wraps a context error or an errno.
//
// A retry can follow a request that the receiver has already processed, so
// receivers may see duplicates.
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
	"syscall"
	"time"
)

var (
	ErrInvalidURL = errors.New("webhook: invalid URL")
	ErrBlocked    = errors.New("webhook: destination is not a public address")
	ErrTooLarge   = errors.New("webhook: response body is too large")
)

const (
	maxAttempts    = 3
	backoffStep    = 100 * time.Millisecond
	maxHeaderBytes = 64 << 10
	maxHostLength  = 253
)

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

type Client struct {
	cfg   Config
	mu    sync.Mutex
	hosts map[string]*hostSlots // only hosts in use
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

// Deliver posts body to rawURL in at most three attempts.
func (c *Client) Deliver(ctx context.Context, rawURL string, secret, body []byte) (Result, error) {
	dest, err := parseDestination(rawURL)
	if err != nil {
		return Result{}, err
	}
	release, err := c.acquire(ctx, dest.slot)
	if err != nil {
		return Result{}, err
	}
	defer release()

	for attempt := 1; ; attempt++ {
		result, err := c.attempt(ctx, dest, attempt, secret, body)
		c.logFailure(dest.host, attempt, result.Status, err, len(body))
		if attempt == maxAttempts || !shouldRetry(result.Status, err) {
			return result, err
		}
		if err := wait(ctx, time.Duration(attempt)*backoffStep); err != nil {
			return Result{}, err
		}
	}
}

// logFailure never receives the signature, the secret, the body or the path.
func (c *Client) logFailure(host string, attempt, status int, err error, size int) {
	outcome := "unexpected status"
	if err != nil {
		outcome = err.Error()
	} else if status >= 200 && status < 300 {
		return
	}
	c.cfg.Logf("webhook delivery failed: host=%s attempt=%d status=%d outcome=%q request_bytes=%d",
		host, attempt, status, outcome, size)
}

func shouldRetry(status int, err error) bool {
	if err != nil {
		var failure *deliveryError
		return errors.As(err, &failure) && failure.retry
	}
	return isRetryStatus(status)
}

func isRetryStatus(status int) bool {
	return status == http.StatusBadGateway || status == http.StatusServiceUnavailable ||
		status == http.StatusGatewayTimeout
}

func wait(ctx context.Context, delay time.Duration) error {
	if ctx.Err() != nil {
		return contextError(ctx)
	}
	timer := time.NewTimer(delay)
	defer timer.Stop()
	select {
	case <-timer.C:
		return nil
	case <-ctx.Done():
		return contextError(ctx)
	}
}

// ---- Errors ----------------------------------------------------------------

// deliveryError has a fixed reason. cause is nil, a context error or an errno,
// none of which can contain request data.
type deliveryError struct {
	reason string
	retry  bool
	cause  error
}

func (e *deliveryError) Error() string {
	if e.cause == nil {
		return "webhook: " + e.reason
	}
	return "webhook: " + e.reason + ": " + e.cause.Error()
}

func (e *deliveryError) Unwrap() error { return e.cause }

func contextError(ctx context.Context) error {
	return &deliveryError{reason: "delivery stopped", cause: ctx.Err()}
}

// networkError describes a retryable failure and keeps only a safe cause.
func networkError(ctx context.Context, reason string, err error) error {
	failure := &deliveryError{reason: reason, retry: true, cause: ctx.Err()}
	if failure.cause != nil {
		return failure
	}
	var errno syscall.Errno
	switch {
	case errors.Is(err, context.Canceled):
		failure.cause = context.Canceled
	case errors.Is(err, context.DeadlineExceeded):
		failure.cause = context.DeadlineExceeded
	case errors.As(err, &errno):
		failure.cause = errno
	}
	return failure
}

// isCertificateError reports whether a handshake failed because of a
// certificate. crypto/tls has an error type only for a certificate that fails
// verification. One that cannot be parsed or used gives a plain error, which
// only its text identifies. That text is matched here but never passed on. If
// its wording ever changes, such a handshake is retried, but never accepted.
func isCertificateError(err error) bool {
	var verification *tls.CertificateVerificationError
	return errors.As(err, &verification) || strings.Contains(err.Error(), "certificate")
}

// ---- Destination -----------------------------------------------------------

type destination struct {
	url  *url.URL
	host string // without brackets or port
	port string
	slot string // normalized host, the key for PerHost
}

func parseDestination(rawURL string) (destination, error) {
	u, err := url.Parse(rawURL)
	if err != nil || u.Scheme != "https" || u.User != nil {
		return destination{}, ErrInvalidURL
	}
	host, port := u.Hostname(), u.Port()
	if port == "" {
		port = "443"
	}
	if port != "443" && port != "8443" {
		return destination{}, ErrInvalidURL
	}
	slot := strings.ToLower(strings.TrimSuffix(host, "."))
	literal, err := netip.ParseAddr(host)
	if err != nil && !validHostName(slot) {
		return destination{}, ErrInvalidURL
	}
	// A zone can hold any text of any length. Refusing it here keeps it out of
	// the log, where it could forge fields.
	if err == nil && literal.Zone() != "" {
		return destination{}, ErrBlocked
	}
	return destination{url: u, host: host, port: port, slot: slot}, nil
}

func validHostName(host string) bool {
	if host == "" || len(host) > maxHostLength {
		return false
	}
	for _, r := range host {
		if (r < 'a' || r > 'z') && (r < '0' || r > '9') && r != '-' && r != '.' && r != '_' {
			return false
		}
	}
	return true
}

func prefixes(list ...string) []netip.Prefix {
	parsed := make([]netip.Prefix, len(list))
	for i, text := range list {
		parsed[i] = netip.MustParsePrefix(text)
	}
	return parsed
}

var (
	blockedIPv4 = prefixes("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
		"169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16",
		"198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3")
	globalIPv6  = prefixes("2000::/3")
	blockedIPv6 = prefixes("2001::/23", "2001:db8::/32", "2002::/16")
)

func contains(list []netip.Prefix, addr netip.Addr) bool {
	for _, prefix := range list {
		if prefix.Contains(addr) {
			return true
		}
	}
	return false
}

// isPublic is the whole address policy. An IPv4-mapped address is judged as
// IPv4. The zone is checked first, because Unmap would drop it.
func isPublic(addr netip.Addr) bool {
	if !addr.IsValid() || addr.Zone() != "" {
		return false
	}
	addr = addr.Unmap()
	if addr.Is4() {
		return !contains(blockedIPv4, addr)
	}
	return contains(globalIPv6, addr) && !contains(blockedIPv6, addr)
}

// pickAddress resolves the host, checks every address and returns one of them
// with the port. Later attempts move on to the next address.
func (c *Client) pickAddress(ctx context.Context, dest destination, attempt int) (string, error) {
	var addrs []netip.Addr
	if literal, err := netip.ParseAddr(dest.host); err == nil {
		addrs = []netip.Addr{literal}
	} else if addrs, err = c.cfg.Resolve(ctx, dest.host); err != nil {
		return "", networkError(ctx, "name resolution failed", err)
	}
	if len(addrs) == 0 {
		return "", ErrBlocked
	}
	for _, addr := range addrs {
		if !isPublic(addr) {
			return "", ErrBlocked
		}
	}
	chosen := addrs[(attempt-1)%len(addrs)].Unmap()
	return net.JoinHostPort(chosen.String(), dest.port), nil
}

// ---- One attempt -----------------------------------------------------------

func (c *Client) attempt(ctx context.Context, dest destination, number int, secret, body []byte) (Result, error) {
	ctx, cancel := context.WithTimeout(ctx, c.cfg.Timeout)
	defer cancel()

	address, err := c.pickAddress(ctx, dest, number)
	if err != nil {
		return Result{}, err
	}
	raw, err := c.cfg.Dial(ctx, "tcp", address)
	if err != nil {
		return Result{}, networkError(ctx, "connection failed", err)
	}
	defer raw.Close()
	// Closing the connection ends every pending read and write.
	stop := context.AfterFunc(ctx, func() { raw.Close() })
	defer stop()

	conn := tls.Client(raw, &tls.Config{
		RootCAs:    c.cfg.RootCAs,
		ServerName: dest.host,
		MinVersion: tls.VersionTLS12,
	})
	if err := conn.HandshakeContext(ctx); err != nil {
		if isCertificateError(err) {
			return Result{}, &deliveryError{reason: "certificate rejected"}
		}
		return Result{}, networkError(ctx, "TLS handshake failed", err)
	}
	return c.exchange(ctx, raw, conn, dest, secret, body)
}

// exchange sends one request and reads one response directly on the
// connection. http.Client would parse Location even when it does not follow
// it, and http.Transport can still be reading body after it has returned.
func (c *Client) exchange(ctx context.Context, raw net.Conn, conn *tls.Conn, dest destination, secret, body []byte) (Result, error) {
	req, err := http.NewRequest(http.MethodPost, "/", bytes.NewReader(body))
	if err != nil {
		return Result{}, &deliveryError{reason: "request could not be built"}
	}
	req.URL = dest.url
	req.Host = strings.TrimSuffix(dest.url.Host, ":")
	req.Close = true
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept-Encoding", "gzip")
	req.Header.Set("X-Meridian-Signature", sign(c.cfg.Now(), secret, body))

	// Write in the background: a server may answer before it has read a large
	// body. Do not return until the writer has stopped using body.
	written := make(chan struct{})
	go func() {
		defer close(written)
		_ = req.Write(conn) // a failed write shows up as a missing response
	}()
	defer func() {
		raw.Close()
		<-written
	}()

	limited := &io.LimitedReader{R: conn, N: maxHeaderBytes}
	reader := bufio.NewReader(limited)
	var resp *http.Response
	for {
		resp, err = http.ReadResponse(reader, req)
		if err != nil {
			if limited.N <= 0 && ctx.Err() == nil {
				return Result{}, &deliveryError{reason: "response headers are too large"}
			}
			return Result{}, networkError(ctx, "no valid response", err)
		}
		if resp.StatusCode >= 200 || resp.StatusCode == http.StatusSwitchingProtocols {
			break // anything else is an interim response
		}
	}
	limited.N = math.MaxInt64 // readBody enforces MaxBody

	// resp.Body is not closed on purpose: Close would read it to its end.
	content, err := c.readBody(ctx, resp)
	if err != nil {
		return Result{}, err
	}
	return Result{Status: resp.StatusCode, Body: content}, nil
}

func sign(now time.Time, secret, body []byte) string {
	timestamp := strconv.FormatInt(now.Unix(), 10)
	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte(timestamp + "."))
	mac.Write(body)
	return "t=" + timestamp + ",v1=" + hex.EncodeToString(mac.Sum(nil))
}

// receivedBody remembers whether receiving the body failed. That tells a
// broken connection from content that arrived but is not valid gzip.
type receivedBody struct {
	source  io.Reader
	failure error
}

func (b *receivedBody) Read(p []byte) (int, error) {
	n, err := b.source.Read(p)
	if err != nil && err != io.EOF {
		b.failure = err
	}
	return n, err
}

// readBody returns the decompressed body if it fits in MaxBody bytes.
func (c *Client) readBody(ctx context.Context, resp *http.Response) ([]byte, error) {
	received := &receivedBody{source: resp.Body}
	unreadable := func(err error) error {
		if received.failure != nil {
			return networkError(ctx, "response body unreadable", err)
		}
		// The receiver has answered, so only its status can justify a retry.
		return &deliveryError{
			reason: "response body could not be decoded",
			retry:  isRetryStatus(resp.StatusCode),
		}
	}

	var source io.Reader = received
	if strings.EqualFold(strings.TrimSpace(resp.Header.Get("Content-Encoding")), "gzip") {
		unzipped, err := gzip.NewReader(received)
		if err == io.EOF {
			return []byte{}, nil // no body at all
		}
		if err != nil {
			return nil, unreadable(err)
		}
		source = unzipped
	}
	content, err := io.ReadAll(io.LimitReader(source, c.cfg.MaxBody))
	if err != nil {
		return nil, unreadable(err)
	}
	if int64(len(content)) < c.cfg.MaxBody {
		return content, nil
	}
	// The limit is reached. Probe for one more byte instead of reading
	// MaxBody+1, which would overflow when MaxBody is MaxInt64.
	var extra [1]byte
	n, err := io.ReadFull(source, extra[:])
	if n > 0 {
		return nil, ErrTooLarge
	}
	if err != io.EOF {
		return nil, unreadable(err)
	}
	return content, nil
}

// ---- Slots per host --------------------------------------------------------

type hostSlots struct {
	tokens chan struct{}
	users  int // deliveries holding or awaiting a slot, guarded by Client.mu
}

// acquire waits for a slot and returns the function that gives it back.
func (c *Client) acquire(ctx context.Context, host string) (func(), error) {
	c.mu.Lock()
	slots := c.hosts[host]
	if slots == nil {
		slots = &hostSlots{tokens: make(chan struct{}, c.cfg.PerHost)}
		c.hosts[host] = slots
	}
	slots.users++
	c.mu.Unlock()

	leave := func() {
		c.mu.Lock()
		defer c.mu.Unlock()
		slots.users--
		if slots.users == 0 {
			delete(c.hosts, host)
		}
	}
	if ctx.Err() == nil {
		select {
		case slots.tokens <- struct{}{}:
			return func() {
				<-slots.tokens
				leave()
			}, nil
		case <-ctx.Done():
		}
	}
	leave()
	return nil, contextError(ctx)
}
<<<END>>>
<<<FILE schema.ts>>>
/**
 * Validation library whose static types match its runtime behavior.
 *
 * Each schema kind is one small function behind the Schema interface. Input
 * objects are read only through own-property checks, and output objects are
 * built with Object.fromEntries, which defines own data properties. A key such
 * as `__proto__` therefore never reaches a prototype.
 */

const MAX_ISSUES = 100;
const MAX_DEPTH = 500;
const MAX_BIGINT_LENGTH = 40;
const BIGINT_PATTERN = /^(?:0|-?[1-9][0-9]*)$/;

// ---- Public types ----------------------------------------------------------

export type IssueCode = "type" | "range" | "missing" | "unknown_key" | "tag" | "depth";

export interface Issue {
  readonly path: string;
  readonly code: IssueCode;
}

/** T occurs only in the result of check, which makes Schema covariant. */
export interface Schema<out T> {
  check(input: unknown, place: Place, run: Run): Checked<T>;
}

export type Infer<S> = S extends Schema<infer T> ? T : never;

export type ParseResult<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly issues: Issue[] };

// ---- Validation state ------------------------------------------------------

type Checked<T> = { readonly ok: true; readonly value: T } | { readonly ok: false };

const FAILED: { readonly ok: false } = { ok: false };

function pass<T>(value: T): Checked<T> {
  return { ok: true, value };
}

/** A position in the input, linked to its parent. */
interface Place {
  readonly parent: Place | undefined;
  readonly key: string | number;
  readonly depth: number;
}

const ROOT: Place = { parent: undefined, key: "", depth: 0 };

function below(parent: Place, key: string | number): Place {
  return { parent, key, depth: parent.depth + 1 };
}

/** Render a JSON Pointer. This happens only when an issue is reported. */
function pointer(place: Place): string {
  let path = "";
  let current = place;
  while (current.parent !== undefined) {
    path = "/" + String(current.key).replace(/~/g, "~0").replace(/\//g, "~1") + path;
    current = current.parent;
  }
  return path;
}

/** Collects issues. Every loop stops once the run is full. */
class Run {
  readonly issues: Issue[] = [];

  get full(): boolean {
    return this.issues.length >= MAX_ISSUES;
  }

  fail(code: IssueCode, place: Place): { readonly ok: false } {
    if (!this.full) {
      this.issues.push({ path: pointer(place), code });
    }
    return FAILED;
  }
}

/** Check one value, unless it is nested too deeply. */
function visit<T>(schema: Schema<T>, input: unknown, place: Place, run: Run): Checked<T> {
  return place.depth > MAX_DEPTH ? run.fail("depth", place) : schema.check(input, place, run);
}

export function parse<T>(schema: Schema<T>, input: unknown): ParseResult<T> {
  const run = new Run();
  const checked = visit(schema, input, ROOT, run);
  return checked.ok ? { ok: true, value: checked.value } : { ok: false, issues: run.issues };
}

// ---- Scalars ---------------------------------------------------------------

interface Bounds {
  readonly min?: number;
  readonly max?: number;
}

function inBounds(size: number, { min = -Infinity, max = Infinity }: Bounds): boolean {
  return size >= min && size <= max;
}

function countCodePoints(text: string): number {
  let count = 0;
  for (const _point of text) {
    count += 1;
  }
  return count;
}

// ---- Objects ---------------------------------------------------------------

/** Marks a key that may be absent. It is not a Schema, so it fits only in a shape. */
interface OptionalField<out T> {
  readonly optional: Schema<T>;
}

type Field = Schema<unknown> | OptionalField<unknown>;
type Shape = { readonly [key: string]: Field };
type Fields = ReadonlyMap<string, Field>;

interface ObjectSchema<out T> extends Schema<T> {
  readonly fields: Fields;
}

type Flatten<T> = { [K in keyof T]: T[K] };

type FieldValue<F> =
  F extends OptionalField<infer T> ? T : F extends Schema<infer T> ? T : never;

type OptionalKeys<S> = {
  [K in keyof S]-?: S[K] extends OptionalField<unknown> ? K : never;
}[keyof S];

type ObjectOf<S> = Flatten<
  { [K in Exclude<keyof S, OptionalKeys<S>>]: FieldValue<S[K]> } & {
    [K in OptionalKeys<S>]?: FieldValue<S[K]>;
  }
>;

function isObject(input: unknown): input is object {
  return typeof input === "object" && input !== null && !Array.isArray(input);
}

/** Read a key that is known to be an own property of input. */
function readOwn(input: object, key: string): unknown {
  return Reflect.get(input, key);
}

/**
 * Check declared fields in order, then look for unknown keys. A tagged union
 * passes its tag, which is accepted and copied to the output.
 */
function checkFields(
  input: object,
  fields: Fields,
  place: Place,
  run: Run,
  tag?: readonly [key: string, value: string],
): Checked<unknown> {
  const issuesBefore = run.issues.length;
  const entries: (readonly [string, unknown])[] = tag === undefined ? [] : [tag];

  for (const [key, field] of fields) {
    if (run.full) {
      return FAILED;
    }
    const isOptional = "optional" in field;
    if (Object.hasOwn(input, key)) {
      const schema = "optional" in field ? field.optional : field;
      const checked = visit(schema, readOwn(input, key), below(place, key), run);
      if (checked.ok) {
        entries.push([key, checked.value]);
      }
    } else if (!isOptional) {
      run.fail("missing", below(place, key));
    }
  }

  for (const key of Object.keys(input)) {
    if (run.full) {
      return FAILED;
    }
    if (!fields.has(key) && (tag === undefined || key !== tag[0])) {
      run.fail("unknown_key", below(place, key));
    }
  }

  return run.issues.length === issuesBefore ? pass(Object.fromEntries(entries)) : FAILED;
}

// ---- Tagged unions ---------------------------------------------------------

type Variants = { readonly [tag: string]: ObjectSchema<object> };

/** A numeric-looking tag is a number in keyof, but a string in the input. */
type TagName<K> = K extends string ? K : K extends number ? `${K}` : never;

/**
 * Build one object type per variant, each with its own literal tag, and then
 * index the mapped type by all of its keys. The result is a union of separate
 * object types, which is what lets `switch` narrow on the tag.
 */
type TaggedOf<K extends string, V> = {
  [Tag in keyof V]-?: Flatten<{ [P in K]: TagName<Tag> } & Infer<V[Tag]>>;
}[keyof V];

// ---- Schema constructors ---------------------------------------------------

export const s = {
  /** A string whose length is counted in Unicode code points. */
  string(bounds: Bounds = {}): Schema<string> {
    return {
      check(input, place, run) {
        if (typeof input !== "string") {
          return run.fail("type", place);
        }
        return inBounds(countCodePoints(input), bounds) ? pass(input) : run.fail("range", place);
      },
    };
  },

  /** A safe integer. */
  int(bounds: Bounds = {}): Schema<number> {
    return {
      check(input, place, run) {
        if (typeof input !== "number" || !Number.isSafeInteger(input)) {
          return run.fail("type", place);
        }
        return inBounds(input, bounds) ? pass(input) : run.fail("range", place);
      },
    };
  },

  /** A decimal string, converted to a bigint. */
  bigint(): Schema<bigint> {
    return {
      check(input, place, run) {
        const valid =
          typeof input === "string" &&
          input.length <= MAX_BIGINT_LENGTH &&
          BIGINT_PATTERN.test(input);
        return valid ? pass(BigInt(input)) : run.fail("type", place);
      },
    };
  },

  literal<const V extends string | number | boolean>(value: V): Schema<V> {
    return {
      check(input, place, run) {
        return input === value ? pass(value) : run.fail("type", place);
      },
    };
  },

  array<T>(item: Schema<T>, options: { readonly max: number }): Schema<T[]> {
    return {
      check(input, place, run) {
        if (!Array.isArray(input)) {
          return run.fail("type", place);
        }
        if (input.length > options.max) {
          return run.fail("range", place);
        }
        const issuesBefore = run.issues.length;
        const values: T[] = [];
        for (let index = 0; index < input.length && !run.full; index += 1) {
          const element: unknown = input[index];
          const checked = visit(item, element, below(place, index), run);
          if (checked.ok) {
            values.push(checked.value);
          }
        }
        return run.issues.length === issuesBefore ? pass(values) : FAILED;
      },
    };
  },

  /** Marks a key of an object shape that may be absent. */
  optional<T>(schema: Schema<T>): OptionalField<T> {
    return { optional: schema };
  },

  /** An object with exactly the declared keys. */
  object<S extends Shape>(shape: S): ObjectSchema<ObjectOf<S>> {
    const declared: Shape = shape;
    const fields: Fields = new Map(Object.entries(declared));
    return {
      fields,
      check(input, place, run) {
        if (!isObject(input)) {
          return run.fail("type", place);
        }
        // Sound: on success checkFields returns exactly the declared keys, each
        // holding what its own schema produced. ObjectOf<S> describes the same.
        return checkFields(input, fields, place, run) as Checked<ObjectOf<S>>;
      },
    };
  },

  /** An object whose `key` property selects one of the variants. */
  tagged<const K extends string, V extends Variants>(
    key: K,
    variants: V,
  ): Schema<TaggedOf<K, V>> {
    const declared: Variants = variants;
    const byTag = new Map(Object.entries(declared)); // no inherited names
    return {
      check(input, place, run) {
        if (!isObject(input)) {
          return run.fail("type", place);
        }
        const tagPlace = below(place, key);
        if (!Object.hasOwn(input, key)) {
          return run.fail("tag", tagPlace);
        }
        if (tagPlace.depth > MAX_DEPTH) {
          return run.fail("depth", tagPlace);
        }
        const tag = readOwn(input, key);
        const variant = typeof tag === "string" ? byTag.get(tag) : undefined;
        if (typeof tag !== "string" || variant === undefined) {
          return run.fail("tag", tagPlace);
        }
        // Sound: the value holds the tag that selected this variant plus the
        // variant's own fields, which is one member of the union TaggedOf<K, V>.
        return checkFields(input, variant.fields, place, run, [key, tag]) as Checked<
          TaggedOf<K, V>
        >;
      },
    };
  },

  /** Defers a schema so that it can refer to itself. */
  lazy<T>(get: () => Schema<T>): Schema<T> {
    let resolved: Schema<T> | undefined;
    return {
      check(input, place, run) {
        resolved ??= get();
        return resolved.check(input, place, run);
      },
    };
  },
};
<<<END>>>
<<<FILE canon.mjs>>>
// Canonicalize JSON, one document per line, and print its SHA-256.
//
// JSON.parse is unsuitable: it rounds numbers and hides duplicate keys. This
// parser works on bytes and keeps its own stack. It writes canonical text
// straight into `out`, in input order. Objects whose keys were out of order are
// recorded, and one final pass moves their members, so text is never copied
// again per nesting level.
import { isUtf8 } from "node:buffer";
import { hash } from "node:crypto";

const MAX_EXPONENT = 1_000_000;
const CHUNK_SIZE = 1 << 18; // characters of output collected before a write
const CACHE_LIMIT = 1 << 17;
const SMALL_OBJECT = 8; // up to this many keys, a linear search beats a Set

const NEWLINE = 0x0a;
const QUOTE = 0x22;
const PLUS = 0x2b;
const COMMA = 0x2c;
const MINUS = 0x2d;
const DOT = 0x2e;
const SLASH = 0x2f;
const ZERO = 0x30;
const NINE = 0x39;
const COLON = 0x3a;
const OPEN_ARRAY = 0x5b;
const BACKSLASH = 0x5c;
const CLOSE_ARRAY = 0x5d;
const LOWER_E = 0x65;
const LOWER_U = 0x75;
const OPEN_OBJECT = 0x7b;
const CLOSE_OBJECT = 0x7d;

const HEX_DIGITS = Buffer.from("0123456789abcdef");
const HEX_VALUE = new Int8Array(256).fill(-1);
for (let i = 0; i < 16; i++) {
  HEX_VALUE[HEX_DIGITS[i]] = i;
  HEX_VALUE[HEX_DIGITS[i] & ~0x20] = i > 9 ? i : -1; // upper case
}
for (let i = 0; i < 10; i++) HEX_VALUE[ZERO + i] = i;

// Letter after the backslash for control characters with a short escape.
const SHORT_ESCAPE = new Map([[8, 0x62], [9, 0x74], [10, 0x6e], [12, 0x66], [13, 0x72]]);
const ESCAPE_LETTERS = new Set(Buffer.from('"\\/bfnrt'));
const WORDS = new Map(["true", "false", "null"].map((word) => [word.charCodeAt(0), Buffer.from(word)]));

// The byte that each two-character escape of canonical text stands for.
const UNESCAPED = new Map([[QUOTE, QUOTE], [BACKSLASH, BACKSLASH]]);
for (const [byte, letter] of SHORT_ESCAPE) UNESCAPED.set(letter, byte);

// ---- Parser state -----------------------------------------------------------

// Every line of `input` ends with a newline byte. No token can contain one, so
// the parsing functions need no other bounds check.
let input = Buffer.alloc(0);
let cursor = 0;
let out = Buffer.alloc(1024);
let length = 0; // bytes of `out` in use
let reordered = Buffer.alloc(0);

// A growable stack of integers. Hostile input can nest hundreds of thousands of
// objects with several keys each. JavaScript arrays for every one of them would
// break the memory limit, so their state lives in a few flat stacks, which are
// reused from line to line.
class IntStack {
  constructor() {
    this.items = new Int32Array(1024);
    this.size = 0;
  }

  push(value) {
    if (this.size === this.items.length) {
      const larger = new Int32Array(2 * this.size);
      larger.set(this.items);
      this.items = larger;
    }
    this.items[this.size++] = value;
  }
}

// One entry per open container: the index of an object's first member in the
// two member stacks, or IN_ARRAY.
const IN_ARRAY = -1;
const containers = new IntStack();

// The members of all open objects. An inner object closes before its parent
// gets another member, so each object's members are contiguous when it closes.
const memberStarts = new IntStack(); // where the member's key begins in `out`
const memberMarks = new IntStack(); // records.size at that moment

// The keys of open objects with more than SMALL_OBJECT members, as Sets. An
// object is identified by the index of its first member.
const largeObjects = new Map();

// Closed objects to reorder, inner objects before outer ones. A record is the
// first of its slots in the three parallel stacks below. It has one slot per
// member in input order, then an end slot. The member in slot i occupies
// savedStarts[i] to savedStarts[i + 1] - 1 and contains the records
// savedMarks[i] to savedMarks[i + 1] - 1. savedOrder lists the member slots in
// key order.
const records = new IntStack();
const savedStarts = new IntStack();
const savedMarks = new IntStack();
const savedOrder = new IntStack();

// Parsing functions return null when done, MORE when another value must
// follow, or an error code.
const MORE = "MORE";

// ---- Keys -------------------------------------------------------------------

// Keys are compared as they stand in `out`, by their unescaped UTF-8 bytes. The
// default sort compares UTF-16 units instead, which would place surrogate pairs
// before U+E000 to U+FFFF.

// The key byte whose canonical text begins at `at`, or -1 at the closing quote.
function keyByte(at) {
  const byte = out[at];
  if (byte === QUOTE) return -1;
  if (byte !== BACKSLASH) return byte;
  const letter = out[at + 1];
  if (letter !== LOWER_U) return UNESCAPED.get(letter);
  return HEX_VALUE[out[at + 4]] * 16 + HEX_VALUE[out[at + 5]];
}

// Compare the keys whose opening quotes are at `a` and `b`. Equal keys have the
// same canonical text, so only the first difference needs unescaping. Two
// \u00xx escapes differ in their hex digits, which sort like their values.
function compareKeys(a, b) {
  for (;;) {
    a++;
    b++;
    const byte = out[a];
    if (byte !== out[b]) return keyByte(a) - keyByte(b);
    if (byte === QUOTE) return 0;
    if (byte === BACKSLASH) {
      if (out[a + 1] !== out[b + 1]) return keyByte(a) - keyByte(b);
      a++;
      b++;
    }
  }
}

// The first six key bytes as one number, which settles most comparisons.
function keyRank(start) {
  let rank = 0;
  let at = start + 1;
  for (let i = 0; i < 6; i++) {
    const byte = keyByte(at);
    rank = rank * 256 + Math.max(byte, 0);
    if (byte < 0) continue; // stay at the closing quote
    if (out[at] !== BACKSLASH) at += 1;
    else at += out[at + 1] === LOWER_U ? 6 : 2;
  }
  return rank;
}

// The canonical text of a key, one character per byte, for use in a Set. It
// keeps the opening quote: V8 hashes strings that look like integers
// predictably, and the quote prevents that, so chosen keys cannot be made to
// collide.
function keyText(start) {
  let end = start + 1;
  while (out[end] !== QUOTE) end += out[end] === BACKSLASH ? 2 : 1;
  return out.toString("latin1", start, end);
}

// ---- Members ----------------------------------------------------------------

// Add the key at `start` to the innermost object. Returns false if the object
// already has it.
function addMember(start) {
  const first = containers.items[containers.size - 1];
  if (memberStarts.size - first < SMALL_OBJECT) {
    for (let i = first; i < memberStarts.size; i++) {
      if (compareKeys(memberStarts.items[i], start) === 0) return false;
    }
  } else {
    let seen = largeObjects.get(first);
    if (seen === undefined) {
      seen = new Set();
      for (let i = first; i < memberStarts.size; i++) seen.add(keyText(memberStarts.items[i]));
      largeObjects.set(first, seen);
    }
    const text = keyText(start);
    if (seen.has(text)) return false;
    seen.add(text);
  }
  memberStarts.push(start);
  memberMarks.push(records.size);
  return true;
}

function isSorted(first) {
  for (let i = first + 1; i < memberStarts.size; i++) {
    if (compareKeys(memberStarts.items[i - 1], memberStarts.items[i]) > 0) return false;
  }
  return true;
}

function saveSlot(start, mark) {
  savedOrder.push(savedStarts.size);
  savedStarts.push(start);
  savedMarks.push(mark);
}

// Record the innermost object, whose last member ends at `length`.
function saveRecord(first) {
  const base = savedStarts.size;
  for (let i = first; i < memberStarts.size; i++) {
    saveSlot(memberStarts.items[i], memberMarks.items[i]);
  }
  const end = savedStarts.size;
  saveSlot(length + 1, records.size);
  records.push(base);
  sortSlots(base, end);
}

// Put the slots base to end - 1 of savedOrder into key order.
function sortSlots(base, end) {
  const order = savedOrder.items;
  const starts = savedStarts.items;
  if (end - base <= SMALL_OBJECT) { // insertion sort, without any allocation
    for (let i = base + 1; i < end; i++) {
      const slot = order[i];
      let at = i;
      for (; at > base && compareKeys(starts[order[at - 1]], starts[slot]) > 0; at--) {
        order[at] = order[at - 1];
      }
      order[at] = slot;
    }
    return;
  }
  const ranks = new Float64Array(end - base);
  for (let i = 0; i < ranks.length; i++) ranks[i] = keyRank(starts[base + i]);
  const slots = Array.from(order.subarray(base, end));
  slots.sort((a, b) => ranks[a - base] - ranks[b - base] || compareKeys(starts[a], starts[b]));
  order.set(slots, base);
}

// ---- Strings ----------------------------------------------------------------

function hex4(at) {
  let value = 0;
  for (let i = 0; i < 4; i++) {
    const digit = HEX_VALUE[input[at + i]];
    if (!(digit >= 0)) return -1;
    value = value * 16 + digit;
  }
  return value;
}

function writeCodePoint(point) {
  if (point < 0x20) {
    out[length++] = BACKSLASH;
    const letter = SHORT_ESCAPE.get(point);
    if (letter !== undefined) {
      out[length++] = letter;
      return;
    }
    out[length++] = LOWER_U;
    out[length++] = ZERO;
    out[length++] = ZERO;
    out[length++] = HEX_DIGITS[point >> 4];
    out[length++] = HEX_DIGITS[point & 15];
  } else if (point < 0x80) {
    if (point === QUOTE || point === BACKSLASH) out[length++] = BACKSLASH;
    out[length++] = point;
  } else if (point < 0x800) {
    out[length++] = 0xc0 | (point >> 6);
    out[length++] = 0x80 | (point & 63);
  } else if (point < 0x10000) {
    out[length++] = 0xe0 | (point >> 12);
    out[length++] = 0x80 | ((point >> 6) & 63);
    out[length++] = 0x80 | (point & 63);
  } else {
    out[length++] = 0xf0 | (point >> 18);
    out[length++] = 0x80 | ((point >> 12) & 63);
    out[length++] = 0x80 | ((point >> 6) & 63);
    out[length++] = 0x80 | (point & 63);
  }
}

// `cursor` is just after a backslash.
function readEscape() {
  const letter = input[cursor++];
  if (letter !== LOWER_U) {
    if (!ESCAPE_LETTERS.has(letter)) return "SYNTAX";
    if (letter !== SLASH) out[length++] = BACKSLASH;
    out[length++] = letter;
    return null;
  }
  let point = hex4(cursor);
  if (point < 0) return "SYNTAX";
  cursor += 4;
  if (point >= 0xdc00 && point < 0xe000) return "SURROGATE";
  if (point >= 0xd800 && point < 0xdc00) {
    const paired = input[cursor] === BACKSLASH && input[cursor + 1] === LOWER_U;
    const low = paired ? hex4(cursor + 2) : -1;
    if (low < 0xdc00 || low >= 0xe000) return "SURROGATE";
    cursor += 6;
    point = 0x10000 + ((point - 0xd800) << 10) + (low - 0xdc00);
  }
  writeCodePoint(point);
  return null;
}

// `cursor` is at the opening quote.
function readString() {
  out[length++] = QUOTE;
  cursor++;
  for (;;) {
    const byte = input[cursor++];
    if (byte < 0x20) return "SYNTAX";
    if (byte === BACKSLASH) {
      const problem = readEscape();
      if (problem !== null) return problem;
      continue;
    }
    out[length++] = byte;
    if (byte === QUOTE) return null;
  }
}

// ---- Numbers ----------------------------------------------------------------

function isDigit(byte) {
  return byte >= ZERO && byte <= NINE;
}

// Writes the digits from the first to the last nonzero one. Both positions are
// noted during a single forward scan, because trimming with /0+$/ takes
// quadratic time on long runs of zeros.
function readNumber() {
  let at = cursor;
  const negative = input[at] === MINUS;
  if (negative) at++;
  let first = -1;
  let last = -1;

  if (!isDigit(input[at])) return "SYNTAX";
  if (input[at] === ZERO) {
    at++;
  } else {
    first = at;
    for (; isDigit(input[at]); at++) if (input[at] !== ZERO) last = at;
  }
  const point = at;
  if (input[at] === DOT) {
    at++;
    if (!isDigit(input[at])) return "SYNTAX";
    for (; isDigit(input[at]); at++) {
      if (input[at] === ZERO) continue;
      if (first < 0) first = at;
      last = at;
    }
  }

  let exponent = 0;
  if ((input[at] | 0x20) === LOWER_E) {
    at++;
    const down = input[at] === MINUS;
    if (down || input[at] === PLUS) at++;
    if (!isDigit(input[at])) return "SYNTAX";
    // Past 10^12 no mantissa can bring the value back into range, so further
    // digits are ignored and the arithmetic stays exact.
    for (; isDigit(input[at]); at++) {
      if (exponent < 1e12) exponent = exponent * 10 + (input[at] - ZERO);
    }
    if (down) exponent = -exponent;
  }
  cursor = at;

  if (first < 0) {
    out[length++] = ZERO;
    return null;
  }
  exponent += last < point ? point - 1 - last : point - last;
  if (exponent < -MAX_EXPONENT || exponent > MAX_EXPONENT) return "NUMBER";
  if (negative) out[length++] = MINUS;
  for (let i = first; i <= last; i++) if (i !== point) out[length++] = input[i];
  if (exponent !== 0) {
    const text = String(exponent);
    out[length++] = LOWER_E;
    for (let i = 0; i < text.length; i++) out[length++] = text.charCodeAt(i);
  }
  return null;
}

// ---- Structure --------------------------------------------------------------

function skipBlanks() {
  while (input[cursor] === 0x20 || input[cursor] === 0x09 || input[cursor] === 0x0d) cursor++;
}

function readWord() {
  const word = WORDS.get(input[cursor]);
  if (word === undefined) return "SYNTAX";
  for (const byte of word) {
    if (input[cursor] !== byte) return "SYNTAX";
    cursor++;
    out[length++] = byte;
  }
  return null;
}

// Read a key and its colon.
function readKey() {
  skipBlanks();
  if (input[cursor] !== QUOTE) return "SYNTAX";
  const start = length;
  const problem = readString();
  if (problem !== null) return problem;
  if (!addMember(start)) return "DUP";
  skipBlanks();
  if (input[cursor] !== COLON) return "SYNTAX";
  cursor++;
  out[length++] = COLON;
  return MORE;
}

function openContainer(opening, closing) {
  out[length++] = opening;
  cursor++;
  skipBlanks();
  if (input[cursor] === closing) {
    out[length++] = closing;
    cursor++;
    return null;
  }
  if (opening === OPEN_ARRAY) {
    containers.push(IN_ARRAY);
    return MORE;
  }
  containers.push(memberStarts.size);
  return readKey();
}

function closeContainer(closing) {
  const first = containers.items[--containers.size];
  if (first !== IN_ARRAY) {
    if (!isSorted(first)) saveRecord(first);
    memberStarts.size = first;
    memberMarks.size = first;
    if (largeObjects.size > 0) largeObjects.delete(first);
  }
  out[length++] = closing;
}

function readValue() {
  skipBlanks();
  const byte = input[cursor];
  if (byte === QUOTE) return readString();
  if (byte === MINUS || isDigit(byte)) return readNumber();
  if (byte === OPEN_OBJECT) return openContainer(OPEN_OBJECT, CLOSE_OBJECT);
  if (byte === OPEN_ARRAY) return openContainer(OPEN_ARRAY, CLOSE_ARRAY);
  return readWord();
}

// After a complete value: close containers until another value must follow.
function finishValue(end) {
  for (;;) {
    skipBlanks();
    if (containers.size === 0) return cursor === end ? null : "SYNTAX";
    const inArray = containers.items[containers.size - 1] === IN_ARRAY;
    const byte = input[cursor++];
    if (byte === COMMA) {
      out[length++] = COMMA;
      return inArray ? MORE : readKey();
    }
    if (byte !== (inArray ? CLOSE_ARRAY : CLOSE_OBJECT)) return "SYNTAX";
    closeContainer(byte);
  }
}

// Forget everything about the previous line, which may have ended in an error.
function resetState() {
  containers.size = 0;
  memberStarts.size = 0;
  memberMarks.size = 0;
  if (largeObjects.size > 0) largeObjects.clear();
  records.size = 0;
  savedStarts.size = 0;
  savedMarks.size = 0;
  savedOrder.size = 0;
}

// Writes the canonical bytes of one line to `out`. Returns null or an error code.
function canonicalize(start, end) {
  resetState();
  const bound = 2 * (end - start) + 16; // no token doubles in size
  if (out.length < bound) out = Buffer.alloc(bound);
  cursor = start;
  length = 0;
  for (;;) {
    let outcome = readValue();
    if (outcome === null) outcome = finishValue(end);
    if (outcome !== MORE) return outcome;
  }
}

// ---- Reordering ---------------------------------------------------------------

// Copy `out` to `reordered` with every recorded object sorted. The records are
// in closing order, so the last one in a range is its rightmost outermost
// object. Working from right to left finds each object without searching and
// copies each byte once.
function reorder() {
  if (reordered.length < length) reordered = Buffer.alloc(out.length);
  let write = length;
  const copy = (from, to) => {
    write -= to - from;
    if (to - from > 64) out.copy(reordered, write, from, to);
    else for (let i = from, j = write; i < to; i++, j++) reordered[j] = out[i];
  };
  const starts = savedStarts.items;
  const marks = savedMarks.items;
  const order = savedOrder.items;

  // The current range of `out`, and the records inside it.
  let from = 0;
  let to = length;
  let low = 0;
  let high = records.size;
  const stack = [];
  for (;;) {
    if (low < high) {
      const base = records.items[high - 1];
      // The end slot is the last one before the next record.
      const end = (high < records.size ? records.items[high] : savedStarts.size) - 1;
      copy(starts[end] - 1, to);
      stack.push({ base, end, next: end, from, low });
    } else {
      copy(from, to);
    }
    if (stack.length === 0) return;
    const frame = stack[stack.length - 1];
    if (frame.next === frame.base) { // continue with the text before this object
      stack.pop();
      from = frame.from;
      to = starts[frame.base];
      low = frame.low;
      high = marks[frame.base];
    } else {
      if (frame.next < frame.end) reordered[--write] = COMMA;
      const slot = order[--frame.next];
      from = starts[slot];
      to = starts[slot + 1] - 1;
      low = marks[slot];
      high = marks[slot + 1];
    }
  }
}

// ---- Lines and output -----------------------------------------------------------

// Results of valid ASCII documents of at most four bytes. Input can hold tens
// of millions of them, and hashing each one again would dominate the run time.
const cache = new Map();

function cacheKey(start, end) {
  let key = 1; // the leading 1 keeps different lengths apart
  for (let at = start; at < end; at++) key = (key << 7) | input[at];
  return key;
}

function processLine(start, end, isAscii) {
  if (!isAscii && !isUtf8(input.subarray(start, end))) return "ERR UTF8\n";
  const key = isAscii && end - start <= 4 ? cacheKey(start, end) : 0;
  const known = key === 0 ? undefined : cache.get(key);
  if (known !== undefined) return known;

  const error = canonicalize(start, end);
  if (error !== null) return `ERR ${error}\n`;
  if (records.size > 0) reorder();
  const text = (records.size > 0 ? reordered : out).toString("utf8", 0, length);
  const line = `${hash("sha256", text, "hex")} ${text}\n`;
  if (key !== 0 && cache.size < CACHE_LIMIT) cache.set(key, line);
  return line;
}

let position = 0;

// Process lines until there is enough output for one write.
function nextChunk() {
  let chunk = "";
  while (position < input.length && chunk.length < CHUNK_SIZE) {
    let end = position;
    let bits = 0;
    for (; input[end] !== NEWLINE; end++) bits |= input[end];
    chunk += processLine(position, end, bits < 0x80);
    position = end + 1;
  }
  return chunk;
}

process.stdout.on("error", () => process.exit(1)); // the reader has gone away

const pieces = [];
for await (const piece of process.stdin) pieces.push(piece);
if (pieces.length > 0 && pieces.at(-1).at(-1) !== NEWLINE) pieces.push(Buffer.from("\n"));
input = Buffer.concat(pieces);
pieces.length = 0;

// The whole output can exceed the longest possible string, so it is written in
// chunks, and each write completes before the next chunk is produced.
while (position < input.length) {
  const chunk = nextChunk();
  await new Promise((resolve) => process.stdout.write(chunk, () => resolve()));
}
<<<END>>>
<<<FILE ledger.sql>>>
-- Multi-tenant double-entry ledger for PostgreSQL 16.
--
-- A superuser runs this once, in one transaction. Everything is created as
-- meridian_owner: a view or definer function owned by a superuser would ignore
-- row-level security and expose every tenant.

CREATE SCHEMA ledger AUTHORIZATION meridian_owner;
SET ROLE meridian_owner;

-- ---------------------------------------------------------------- Tables ----

CREATE TABLE ledger.accounts (
    tenant_id  uuid   NOT NULL,
    account_id text   NOT NULL,
    currency   text   NOT NULL,
    overdraft  bigint NOT NULL,
    -- Always the sum of the account's entries; maintained by apply_entries().
    balance    bigint NOT NULL DEFAULT 0,
    CONSTRAINT accounts_pk PRIMARY KEY (tenant_id, account_id),
    CONSTRAINT accounts_overdraft_not_negative CHECK (overdraft >= 0)
) WITH (fillfactor = 70);

CREATE TABLE ledger.transfers (
    tenant_id       uuid        NOT NULL,
    idempotency_key text        NOT NULL,
    transfer_id     bigint      GENERATED ALWAYS AS IDENTITY,
    from_account    text        NOT NULL,
    to_account      text        NOT NULL,
    amount          bigint      NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT transfers_pk PRIMARY KEY (tenant_id, idempotency_key),
    CONSTRAINT transfers_amount_positive CHECK (amount > 0)
);

CREATE TABLE ledger.entries (
    tenant_id   uuid        NOT NULL,
    account_id  text        NOT NULL,
    entry_id    bigint      GENERATED BY DEFAULT AS IDENTITY,
    transfer_id bigint      NOT NULL,
    amount      bigint      NOT NULL,
    posted_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT entries_pk PRIMARY KEY (tenant_id, account_id, entry_id)
);
-- transfer_id comes first, so that a search by tenant and account has no reason
-- to use this index instead of the primary key.
CREATE INDEX entries_by_transfer ON ledger.entries (transfer_id, tenant_id) INCLUDE (amount);

-- Transfers that did not sum to zero after some statement. A deferred trigger
-- checks each one again at commit and then removes its row.
CREATE TABLE ledger.unbalanced_transfers (
    tenant_id   uuid   NOT NULL,
    transfer_id bigint NOT NULL
);
-- Rows are looked up one at a time. Without an index, the commit of a load that
-- spreads its transfers over several statements would take quadratic time.
CREATE INDEX unbalanced_transfers_by_transfer
    ON ledger.unbalanced_transfers (tenant_id, transfer_id);

-- -------------------------------------------------------------- Policies ----

-- The policies use built-in functions only. The view runs them for
-- meridian_app, which may not execute a helper function in this schema. The
-- tenant expression is therefore repeated; generating the policies would need
-- dynamic SQL. A missing, empty or malformed tenant yields NULL, which matches
-- no row.

ALTER TABLE ledger.accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.accounts FORCE ROW LEVEL SECURITY;
CREATE POLICY accounts_tenant ON ledger.accounts TO meridian_owner
    USING (tenant_id = CASE
        WHEN pg_input_is_valid(current_setting('meridian.tenant', true), 'uuid')
        THEN current_setting('meridian.tenant', true)::uuid END);

ALTER TABLE ledger.transfers ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.transfers FORCE ROW LEVEL SECURITY;
CREATE POLICY transfers_tenant ON ledger.transfers TO meridian_owner
    USING (tenant_id = CASE
        WHEN pg_input_is_valid(current_setting('meridian.tenant', true), 'uuid')
        THEN current_setting('meridian.tenant', true)::uuid END);

ALTER TABLE ledger.entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.entries FORCE ROW LEVEL SECURITY;
CREATE POLICY entries_tenant ON ledger.entries TO meridian_owner
    USING (tenant_id = CASE
        WHEN pg_input_is_valid(current_setting('meridian.tenant', true), 'uuid')
        THEN current_setting('meridian.tenant', true)::uuid END);

ALTER TABLE ledger.unbalanced_transfers ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger.unbalanced_transfers FORCE ROW LEVEL SECURITY;
CREATE POLICY unbalanced_transfers_tenant ON ledger.unbalanced_transfers TO meridian_owner
    USING (tenant_id = CASE
        WHEN pg_input_is_valid(current_setting('meridian.tenant', true), 'uuid')
        THEN current_setting('meridian.tenant', true)::uuid END);

-- ------------------------------------------------------ Internal helpers ----

-- Every function pins search_path, with pg_temp last, and qualifies its
-- tables, so neither a caller's path nor temporary objects can redirect it.

CREATE FUNCTION ledger.current_tenant() RETURNS uuid
LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_setting text := current_setting('meridian.tenant', true);
BEGIN
    IF v_setting IS NULL OR NOT pg_input_is_valid(v_setting, 'uuid') THEN
        RAISE EXCEPTION USING ERRCODE = 'MD005', MESSAGE = 'no valid tenant';
    END IF;
    RETURN v_setting::uuid;
END
$$;

-- Account names and keys: not blank, and short enough for an index entry.
CREATE FUNCTION ledger.is_name(p_text text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF p_text IS NULL OR length(p_text) > 255 THEN
        RETURN false;
    END IF;
    RETURN p_text ~ '[^[:space:]]';
END
$$;

-- -------------------------------------------------------------- Triggers ----

-- Runs once per INSERT statement. It updates the cached balances and notes
-- transfers that do not sum to zero yet. Working per statement keeps one large
-- INSERT linear. It sets the tenant of the rows it handles, so it also works
-- for a superuser, whom row-level security does not restrict.
-- Sequential scans are off because a plan cached while the table was small
-- would become slow later.
CREATE FUNCTION ledger.apply_entries() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET enable_seqscan = off
AS $$
DECLARE
    v_saved    text := current_setting('meridian.tenant', true);
    v_tenant   uuid;
    v_accounts bigint;
    v_updated  bigint;
BEGIN
    FOR v_tenant IN SELECT DISTINCT n.tenant_id FROM new_entries AS n LOOP
        PERFORM set_config('meridian.tenant', v_tenant::text, true);

        SELECT count(DISTINCT n.account_id) INTO v_accounts
        FROM new_entries AS n WHERE n.tenant_id = v_tenant;

        UPDATE ledger.accounts AS a
        SET balance = a.balance + d.delta
        FROM (SELECT n.account_id, sum(n.amount) AS delta
              FROM new_entries AS n
              WHERE n.tenant_id = v_tenant
              GROUP BY n.account_id) AS d
        WHERE a.tenant_id = v_tenant AND a.account_id = d.account_id;
        GET DIAGNOSTICS v_updated = ROW_COUNT;
        IF v_updated <> v_accounts THEN
            RAISE EXCEPTION USING ERRCODE = 'MD002', MESSAGE = 'unknown account';
        END IF;

        -- A transfer that this transaction has already noted is checked at
        -- commit anyway. Skipping it here avoids summing it once per statement.
        INSERT INTO ledger.unbalanced_transfers (tenant_id, transfer_id)
        SELECT v_tenant, t.transfer_id
        FROM (SELECT DISTINCT n.transfer_id
              FROM new_entries AS n WHERE n.tenant_id = v_tenant) AS t
        WHERE CASE
            WHEN (SELECT count(*) FROM ledger.unbalanced_transfers AS u
                  WHERE u.tenant_id = v_tenant AND u.transfer_id = t.transfer_id) > 0
            THEN false
            ELSE (SELECT sum(e.amount) FROM ledger.entries AS e
                  WHERE e.tenant_id = v_tenant AND e.transfer_id = t.transfer_id)
                 IS DISTINCT FROM 0
        END;
    END LOOP;
    PERFORM set_config('meridian.tenant', coalesce(v_saved, ''), true);
    RETURN NULL;
END
$$;

CREATE TRIGGER entries_apply
    AFTER INSERT ON ledger.entries
    REFERENCING NEW TABLE AS new_entries
    FOR EACH STATEMENT EXECUTE FUNCTION ledger.apply_entries();

-- PostgreSQL 16 runs deferred triggers as the role that is active at commit,
-- so this check must be SECURITY DEFINER. It sets the tenant from the row
-- itself, because the setting may have changed since. A NULL sum means that
-- the entries cannot be seen, and that counts as failure. Sequential scans are
-- off for the same reason as in apply_entries().
CREATE FUNCTION ledger.check_transfer_balanced() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET enable_seqscan = off
AS $$
DECLARE
    v_saved text := current_setting('meridian.tenant', true);
    v_total numeric;
BEGIN
    PERFORM set_config('meridian.tenant', NEW.tenant_id::text, true);
    SELECT sum(e.amount) INTO v_total
    FROM ledger.entries AS e
    WHERE e.tenant_id = NEW.tenant_id AND e.transfer_id = NEW.transfer_id;
    IF v_total IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION USING ERRCODE = 'integrity_constraint_violation',
            MESSAGE = 'transfer entries do not sum to zero';
    END IF;
    DELETE FROM ledger.unbalanced_transfers AS u
    WHERE u.tenant_id = NEW.tenant_id AND u.transfer_id = NEW.transfer_id;
    PERFORM set_config('meridian.tenant', coalesce(v_saved, ''), true);
    RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER unbalanced_transfers_check
    AFTER INSERT ON ledger.unbalanced_transfers
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ledger.check_transfer_balanced();

CREATE FUNCTION ledger.refuse_change() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION USING ERRCODE = 'restrict_violation',
        MESSAGE = 'ledger records are immutable';
END
$$;

-- Statement level: row triggers never fire on TRUNCATE, nor for rows that
-- row-level security hides.
CREATE TRIGGER entries_immutable
    BEFORE UPDATE OR DELETE OR TRUNCATE ON ledger.entries
    FOR EACH STATEMENT EXECUTE FUNCTION ledger.refuse_change();

-- A note that was changed to name another transfer would hide that transfer
-- from apply_entries(), although no check is pending for it.
CREATE TRIGGER unbalanced_transfers_immutable
    BEFORE UPDATE ON ledger.unbalanced_transfers
    FOR EACH STATEMENT EXECUTE FUNCTION ledger.refuse_change();

-- ------------------------------------------------------------- Interface ----

CREATE FUNCTION ledger.open_account(p_account text, p_currency text, p_overdraft bigint DEFAULT 0)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_tenant uuid := ledger.current_tenant();
BEGIN
    IF NOT ledger.is_name(p_account)
       OR p_currency IS NULL OR p_currency COLLATE "C" !~ '^[A-Z]{3}$'
       OR p_overdraft IS NULL OR p_overdraft < 0 THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'invalid argument';
    END IF;
    INSERT INTO ledger.accounts (tenant_id, account_id, currency, overdraft)
    VALUES (v_tenant, p_account, p_currency, p_overdraft)
    ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'account already exists';
    END IF;
END
$$;

-- Lock order: the key first, then both accounts sorted by name. Concurrent
-- calls with one key queue on the key's unique index, and opposite transfers
-- lock the same account first, so single calls cannot deadlock.
CREATE FUNCTION ledger.post_transfer(p_key text, p_from text, p_to text, p_amount bigint,
                                     p_at timestamptz DEFAULT now())
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_tenant      uuid := ledger.current_tenant();
    v_transfer_id bigint;
    v_existing    ledger.transfers%ROWTYPE;
    v_account     ledger.accounts%ROWTYPE;
    v_from        ledger.accounts%ROWTYPE;
    v_to          ledger.accounts%ROWTYPE;
BEGIN
    IF NOT ledger.is_name(p_key) OR NOT ledger.is_name(p_from) OR NOT ledger.is_name(p_to)
       OR p_from = p_to
       OR p_amount IS NULL OR p_amount <= 0
       OR p_at IS NULL OR NOT isfinite(p_at) THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'invalid argument';
    END IF;

    INSERT INTO ledger.transfers AS t (tenant_id, idempotency_key, from_account, to_account, amount)
    VALUES (v_tenant, p_key, p_from, p_to, p_amount)
    ON CONFLICT DO NOTHING
    RETURNING t.transfer_id INTO v_transfer_id;

    IF v_transfer_id IS NULL THEN
        SELECT t.* INTO v_existing
        FROM ledger.transfers AS t
        WHERE t.tenant_id = v_tenant AND t.idempotency_key = p_key;
        IF (v_existing.from_account, v_existing.to_account, v_existing.amount)
           IS DISTINCT FROM (p_from, p_to, p_amount) THEN
            RAISE EXCEPTION USING ERRCODE = 'MD003', MESSAGE = 'key reused with other arguments';
        END IF;
        RETURN v_existing.transfer_id;
    END IF;

    FOR v_account IN
        SELECT a.* FROM ledger.accounts AS a
        WHERE a.tenant_id = v_tenant AND a.account_id IN (p_from, p_to)
        ORDER BY a.account_id COLLATE "C"
        FOR UPDATE
    LOOP
        IF v_account.account_id = p_from THEN
            v_from := v_account;
        ELSE
            v_to := v_account;
        END IF;
    END LOOP;

    IF v_from.account_id IS NULL OR v_to.account_id IS NULL THEN
        RAISE EXCEPTION USING ERRCODE = 'MD002', MESSAGE = 'unknown account';
    END IF;
    IF v_from.currency <> v_to.currency THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'accounts have different currencies';
    END IF;
    -- numeric, so that the checks themselves cannot overflow
    IF v_from.balance::numeric - p_amount < -(v_from.overdraft::numeric) THEN
        RAISE EXCEPTION USING ERRCODE = 'MD001', MESSAGE = 'insufficient funds';
    END IF;
    IF v_to.balance::numeric + p_amount > 9223372036854775807 THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'balance overflow';
    END IF;

    INSERT INTO ledger.entries (tenant_id, account_id, transfer_id, amount, posted_at)
    VALUES (v_tenant, p_from, v_transfer_id, -p_amount, p_at),
           (v_tenant, p_to,   v_transfer_id,  p_amount, p_at);
    RETURN v_transfer_id;
END
$$;

-- Reads the account's entries once, grouped by UTC day. Everything before the
-- range is counted on its first day.
CREATE FUNCTION ledger.daily_balances(p_account text, p_from date, p_to date)
RETURNS TABLE (day date, closing bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_tenant uuid := ledger.current_tenant();
BEGIN
    IF NOT ledger.is_name(p_account)
       OR p_from IS NULL OR p_to IS NULL
       OR NOT isfinite(p_from) OR NOT isfinite(p_to) THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'invalid argument';
    END IF;
    IF p_to < p_from OR p_to - p_from >= 3660 THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'invalid date range';
    END IF;
    PERFORM 1 FROM ledger.accounts AS a
    WHERE a.tenant_id = v_tenant AND a.account_id = p_account;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'MD002', MESSAGE = 'unknown account';
    END IF;

    -- Backdated transfers can push the balance of a past day beyond bigint,
    -- although the live balance never leaves that range.
    BEGIN
        RETURN QUERY
        WITH changes AS (
            SELECT greatest((e.posted_at AT TIME ZONE 'UTC')::date, p_from) AS change_day,
                   sum(e.amount) AS delta
            FROM ledger.entries AS e
            WHERE e.tenant_id = v_tenant
              AND e.account_id = p_account
              AND (e.posted_at AT TIME ZONE 'UTC')::date <= p_to
            GROUP BY 1
        )
        SELECT d.calendar_day,
               (sum(coalesce(c.delta, 0)) OVER (ORDER BY d.calendar_day))::bigint
        FROM (SELECT p_from + g.n AS calendar_day
              FROM generate_series(0, p_to - p_from) AS g(n)) AS d
        LEFT JOIN changes AS c ON c.change_day = d.calendar_day
        ORDER BY d.calendar_day;
    EXCEPTION WHEN numeric_value_out_of_range THEN
        RAISE EXCEPTION USING ERRCODE = 'MD004', MESSAGE = 'balance overflow';
    END;
END
$$;

-- Partitioning by account lets a filter on account_id reach the primary key.
CREATE VIEW ledger.statement AS
SELECT e.account_id,
       e.entry_id,
       e.transfer_id,
       e.amount,
       (sum(e.amount) OVER (PARTITION BY e.tenant_id, e.account_id
                            ORDER BY e.entry_id
                            ROWS UNBOUNDED PRECEDING))::bigint AS running_balance,
       e.posted_at
FROM ledger.entries AS e;

-- ---------------------------------------------------------------- Grants ----

REVOKE ALL ON SCHEMA ledger FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA ledger FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA ledger FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ledger FROM PUBLIC;

GRANT USAGE ON SCHEMA ledger TO meridian_app;
GRANT EXECUTE ON FUNCTION ledger.open_account(text, text, bigint) TO meridian_app;
GRANT EXECUTE ON FUNCTION ledger.post_transfer(text, text, text, bigint, timestamptz) TO meridian_app;
GRANT EXECUTE ON FUNCTION ledger.daily_balances(text, date, date) TO meridian_app;
GRANT SELECT ON ledger.statement TO meridian_app;

RESET ROLE;
<<<END>>>
<<<FILE SETTLE.cob>>>
*> Nightly interest batch.
*>
*> Input is read in raw blocks with the C library's read() and split here on
*> newline bytes only. LINE SEQUENTIAL files may drop carriage returns and cut
*> long lines, which would let malformed records through.
*>
*> Signs are decoded by hand, because on ASCII systems a signed DISPLAY field
*> does not accept the mainframe characters { A-I } J-R.
IDENTIFICATION DIVISION.
PROGRAM-ID. SETTLE.

DATA DIVISION.
WORKING-STORAGE SECTION.
78 max-details       VALUE 1000000.
78 max-accounts      VALUE 100000.
78 max-total         VALUE 99999999999999999.
78 min-total         VALUE -99999999999999999.
78 hash-modulus      VALUE 100000000000000.
*> cents * (percent * 10000) * days / (100 * 10000 * 360)
78 interest-divisor  VALUE 360000000.
78 block-capacity    VALUE 65536.
*> A line is taken in pieces of at most this size.
78 piece-capacity    VALUE 64.

*> ---- Raw input ----
01 ws-newline            PIC X VALUE X"0A".
01 ws-block              PIC X(block-capacity).
01 ws-stdin              BINARY-LONG VALUE 0.
01 ws-block-capacity     BINARY-DOUBLE VALUE block-capacity.
01 ws-block-length       BINARY-LONG VALUE 0.
01 ws-block-pos          BINARY-LONG VALUE 1.
01 ws-piece-size         BINARY-LONG VALUE 0.
01 ws-text-size          BINARY-LONG VALUE 0.
01 ws-line-length        BINARY-LONG VALUE 0.
01 ws-line-number        PIC 9(7) VALUE 0.
01 ws-trailer-number     PIC 9(7) VALUE 0.

01 ws-input-flag         PIC X VALUE "N".
   88 input-ended        VALUE "Y".
01 ws-found-flag         PIC X VALUE "N".
   88 line-found         VALUE "Y".
01 ws-ended-flag         PIC X VALUE "N".
   88 line-ended         VALUE "Y".
01 ws-overlong-flag      PIC X VALUE "N".
   88 line-overlong      VALUE "Y".

*> ---- Current line, padded with spaces ----
01 ws-line-text          PIC X(128).
01 header-record REDEFINES ws-line-text.
   05 FILLER             PIC X.
   05 header-year        PIC 9(4).
   05 header-month       PIC 9(2).
   05 header-day         PIC 9(2).
   05 header-batch       PIC 9(6).
   05 header-tail        PIC X(113).
01 detail-record REDEFINES ws-line-text.
   05 FILLER             PIC X.
   05 detail-account     PIC 9(10).
   05 detail-principal   PIC 9(13).
   05 detail-rate        PIC 9(6).
   05 detail-days        PIC 9(3).
   05 detail-tail        PIC X(95).
01 trailer-record REDEFINES ws-line-text.
   05 FILLER             PIC X.
   05 trailer-count      PIC 9(7).
   05 trailer-hash       PIC 9(14).
   05 trailer-net        PIC 9(15).
   05 trailer-tail       PIC X(91).

01 ws-sign-char          PIC X.
01 ws-sign-kind          PIC X.
   88 sign-plus          VALUE "+".
   88 sign-minus         VALUE "-".
   88 sign-invalid       VALUE "?".

*> ---- Totals. Each is wider than the field it is compared with. ----
01 ws-detail-count       BINARY-LONG VALUE 0.
01 ws-account-count      BINARY-LONG VALUE 0.
01 ws-current-account    PIC 9(10) VALUE 0.
01 ws-principal          BINARY-DOUBLE VALUE 0.
01 ws-interest           BINARY-DOUBLE VALUE 0.
01 ws-account-principal  BINARY-DOUBLE VALUE 0.
01 ws-account-interest   BINARY-DOUBLE VALUE 0.
01 ws-total-interest     BINARY-DOUBLE VALUE 0.
01 ws-account-sum        BINARY-DOUBLE VALUE 0.
01 ws-net-principal      PIC S9(22) COMP-3 VALUE 0.
01 ws-expected-net       PIC S9(15) COMP-3 VALUE 0.
01 ws-hash-quotient      PIC 9(9) VALUE 0.
01 ws-hash-total         PIC 9(14) VALUE 0.

*> ---- Interest arithmetic: the product needs 22 digits. ----
01 ws-product            PIC 9(22) COMP-3 VALUE 0.
01 ws-quotient           PIC 9(15) COMP-3 VALUE 0.
01 ws-left-over          PIC 9(9) COMP-3 VALUE 0.
01 ws-half               PIC 9(15) COMP-3 VALUE 0.
01 ws-odd                PIC 9 VALUE 0.

*> ---- Calendar ----
01 ws-month-table        PIC X(24) VALUE "312831303130313130313031".
01 FILLER REDEFINES ws-month-table.
   05 ws-month-days      PIC 9(2) OCCURS 12 TIMES.
01 ws-last-day           PIC 9(2) VALUE 0.
01 ws-year-quotient      PIC 9(4) VALUE 0.
01 ws-year-mod-4         PIC 9(3) VALUE 0.
01 ws-year-mod-100       PIC 9(3) VALUE 0.
01 ws-year-mod-400       PIC 9(3) VALUE 0.

*> ---- Report, held back until the whole batch is known to be good ----
01 ws-error-code         PIC X(8).
01 ws-row                BINARY-LONG VALUE 0.
01 ws-account-line.
   05 out-account        PIC 9(10).
   05 FILLER             PIC X VALUE SPACE.
   05 out-principal      PIC S9(17) SIGN IS LEADING SEPARATE.
   05 FILLER             PIC X VALUE SPACE.
   05 out-interest       PIC S9(17) SIGN IS LEADING SEPARATE.
01 ws-total-line.
   05 FILLER             PIC X(6) VALUE "TOTAL ".
   05 out-count          PIC 9(7).
   05 FILLER             PIC X VALUE SPACE.
   05 out-total          PIC S9(17) SIGN IS LEADING SEPARATE.
01 ws-report.
   05 report-row         PIC X(48) OCCURS max-accounts TIMES.

PROCEDURE DIVISION.
main-batch.
    PERFORM next-line
    PERFORM check-header
    PERFORM next-line
    PERFORM UNTIL NOT line-found OR ws-line-text(1:1) NOT = "D"
        PERFORM process-detail
        PERFORM next-line
    END-PERFORM
    PERFORM check-trailer
    PERFORM print-report
    MOVE 0 TO RETURN-CODE
    STOP RUN.

*> ---------------------------------------------------------------- Input ----

*> Read one line into ws-line-text. At the end of input line-found is false,
*> and ws-line-number is the number of the line after the last.
next-line.
    MOVE SPACES TO ws-line-text
    MOVE 0 TO ws-line-length
    MOVE "N" TO ws-found-flag
    MOVE "N" TO ws-ended-flag
    MOVE "N" TO ws-overlong-flag
    ADD 1 TO ws-line-number
    PERFORM UNTIL line-ended
        IF ws-block-pos > ws-block-length AND NOT input-ended
            PERFORM read-block
        END-IF
        IF input-ended
            SET line-ended TO TRUE
        ELSE
            PERFORM take-piece
        END-IF
    END-PERFORM.

read-block.
    CALL "read" USING BY VALUE ws-stdin
                      BY REFERENCE ws-block
                      BY VALUE ws-block-capacity
                RETURNING ws-block-length
    END-CALL
    MOVE 1 TO ws-block-pos
    IF ws-block-length < 0
        DISPLAY "SETTLE: cannot read input" UPON SYSERR
        MOVE 1 TO RETURN-CODE
        STOP RUN
    END-IF
    IF ws-block-length = 0
        SET input-ended TO TRUE
    END-IF.

*> Move the next piece of the line out of the block. Once the buffer holds
*> more than any record needs, the rest of the line may only be spaces, so a
*> line of any length uses fixed memory.
take-piece.
    SET line-found TO TRUE
    COMPUTE ws-piece-size = ws-block-length - ws-block-pos + 1
    IF ws-piece-size > piece-capacity
        MOVE piece-capacity TO ws-piece-size
    END-IF
    MOVE 0 TO ws-text-size
    INSPECT ws-block(ws-block-pos:ws-piece-size)
        TALLYING ws-text-size FOR CHARACTERS BEFORE INITIAL ws-newline
    IF ws-text-size > 0
        IF ws-line-length < piece-capacity
            MOVE ws-block(ws-block-pos:ws-text-size)
                TO ws-line-text(ws-line-length + 1:ws-text-size)
            ADD ws-text-size TO ws-line-length
        ELSE
            IF ws-block(ws-block-pos:ws-text-size) NOT = SPACES
                SET line-overlong TO TRUE
            END-IF
        END-IF
    END-IF
    ADD ws-text-size TO ws-block-pos
    IF ws-text-size < ws-piece-size
        ADD 1 TO ws-block-pos
        SET line-ended TO TRUE
    END-IF.

*> Classify ws-sign-char and replace it with its plain digit.
decode-sign.
    EVALUATE TRUE
        WHEN ws-sign-char = "{"
            SET sign-plus TO TRUE
        WHEN ws-sign-char >= "A" AND ws-sign-char <= "I"
            SET sign-plus TO TRUE
        WHEN ws-sign-char = "}"
            SET sign-minus TO TRUE
        WHEN ws-sign-char >= "J" AND ws-sign-char <= "R"
            SET sign-minus TO TRUE
        WHEN OTHER
            SET sign-invalid TO TRUE
    END-EVALUATE
    INSPECT ws-sign-char CONVERTING "{ABCDEFGHI}JKLMNOPQR"
                                 TO "01234567890123456789".

*> --------------------------------------------------------------- Header ----

*> FUNCTION TEST-DATE-YYYYMMDD rejects years before 1601, so the calendar is
*> checked here.
check-header.
    IF NOT line-found OR line-overlong
       OR ws-line-text(1:1) NOT = "H"
       OR ws-line-text(2:14) IS NOT NUMERIC
       OR header-tail NOT = SPACES
        PERFORM fail-format
    END-IF
    IF header-year < 1 OR header-month < 1 OR header-month > 12
        PERFORM fail-format
    END-IF
    MOVE ws-month-days(header-month) TO ws-last-day
    DIVIDE header-year BY 4   GIVING ws-year-quotient REMAINDER ws-year-mod-4
    DIVIDE header-year BY 100 GIVING ws-year-quotient REMAINDER ws-year-mod-100
    DIVIDE header-year BY 400 GIVING ws-year-quotient REMAINDER ws-year-mod-400
    IF header-month = 2 AND ws-year-mod-4 = 0
       AND (ws-year-mod-100 NOT = 0 OR ws-year-mod-400 = 0)
        MOVE 29 TO ws-last-day
    END-IF
    IF header-day < 1 OR header-day > ws-last-day
        PERFORM fail-format
    END-IF.

*> --------------------------------------------------------------- Detail ----

process-detail.
    MOVE ws-line-text(24:1) TO ws-sign-char
    PERFORM decode-sign
    MOVE ws-sign-char TO ws-line-text(24:1)
    IF sign-invalid OR line-overlong
       OR ws-line-text(2:32) IS NOT NUMERIC
       OR detail-tail NOT = SPACES
        PERFORM fail-format
    END-IF
    IF detail-days < 1 OR detail-days > 366
        PERFORM fail-format
    END-IF
    IF ws-detail-count > 0 AND detail-account < ws-current-account
        MOVE "SEQ" TO ws-error-code
        PERFORM fail-batch
    END-IF
    IF ws-detail-count >= max-details
        PERFORM fail-limit
    END-IF
    IF ws-detail-count = 0 OR detail-account NOT = ws-current-account
        PERFORM start-account
    END-IF

    MOVE detail-principal TO ws-principal
    PERFORM compute-interest
    IF sign-minus
        COMPUTE ws-principal = 0 - ws-principal
        COMPUTE ws-interest = 0 - ws-interest
    END-IF

    ADD 1 TO ws-detail-count
    ADD detail-account TO ws-account-sum
    ADD ws-principal TO ws-net-principal
    ADD ws-principal TO ws-account-principal
    ADD ws-interest TO ws-account-interest
    ADD ws-interest TO ws-total-interest
    IF ws-account-principal > max-total OR ws-account-principal < min-total
       OR ws-account-interest > max-total OR ws-account-interest < min-total
       OR ws-total-interest > max-total OR ws-total-interest < min-total
        PERFORM fail-limit
    END-IF.

*> The limit is checked before the finished account is written to the table.
start-account.
    IF ws-account-count >= max-accounts
        PERFORM fail-limit
    END-IF
    IF ws-account-count > 0
        PERFORM store-account
    END-IF
    ADD 1 TO ws-account-count
    MOVE detail-account TO ws-current-account
    MOVE 0 TO ws-account-principal
    MOVE 0 TO ws-account-interest.

store-account.
    MOVE ws-current-account TO out-account
    MOVE ws-account-principal TO out-principal
    MOVE ws-account-interest TO out-interest
    MOVE ws-account-line TO report-row(ws-account-count).

*> Interest on the unsigned principal: one exact division, rounded once, half
*> to even. The rule is symmetric, so the sign is applied afterwards.
compute-interest.
    COMPUTE ws-product = detail-principal * detail-rate * detail-days
    DIVIDE ws-product BY interest-divisor
        GIVING ws-quotient REMAINDER ws-left-over
    IF ws-left-over * 2 > interest-divisor
        ADD 1 TO ws-quotient
    ELSE
        IF ws-left-over * 2 = interest-divisor
            DIVIDE ws-quotient BY 2 GIVING ws-half REMAINDER ws-odd
            ADD ws-odd TO ws-quotient
        END-IF
    END-IF
    MOVE ws-quotient TO ws-interest.

*> -------------------------------------------------------------- Trailer ----

*> A line after the trailer is reported before any control total.
check-trailer.
    MOVE ws-line-text(37:1) TO ws-sign-char
    PERFORM decode-sign
    MOVE ws-sign-char TO ws-line-text(37:1)
    IF NOT line-found OR line-overlong OR sign-invalid
       OR ws-line-text(1:1) NOT = "T"
       OR ws-line-text(2:36) IS NOT NUMERIC
       OR trailer-tail NOT = SPACES
        PERFORM fail-format
    END-IF
    MOVE trailer-net TO ws-expected-net
    IF sign-minus
        COMPUTE ws-expected-net = 0 - ws-expected-net
    END-IF
    DIVIDE ws-account-sum BY hash-modulus
        GIVING ws-hash-quotient REMAINDER ws-hash-total
    MOVE SPACES TO ws-error-code
    IF trailer-count NOT = ws-detail-count
       OR trailer-hash NOT = ws-hash-total
       OR ws-expected-net NOT = ws-net-principal
        MOVE "TRAILER" TO ws-error-code
    END-IF

    MOVE ws-line-number TO ws-trailer-number
    PERFORM next-line
    IF line-found
        PERFORM fail-format
    END-IF
    IF ws-error-code NOT = SPACES
        MOVE ws-trailer-number TO ws-line-number
        PERFORM fail-batch
    END-IF.

*> --------------------------------------------------------------- Output ----

print-report.
    IF ws-account-count > 0
        PERFORM store-account
    END-IF
    PERFORM VARYING ws-row FROM 1 BY 1 UNTIL ws-row > ws-account-count
        DISPLAY report-row(ws-row)
    END-PERFORM
    MOVE ws-detail-count TO out-count
    MOVE ws-total-interest TO out-total
    DISPLAY ws-total-line.

fail-format.
    MOVE "FORMAT" TO ws-error-code
    PERFORM fail-batch.

fail-limit.
    MOVE "LIMIT" TO ws-error-code
    PERFORM fail-batch.

*> Print the error and stop. The report itself is a normal result, so the exit
*> code is 0.
fail-batch.
    DISPLAY "ERR " FUNCTION TRIM(ws-error-code) " " ws-line-number
    MOVE 0 TO RETURN-CODE
    STOP RUN.
<<<END>>>
<<<FILE download.php>>>
<?php

declare(strict_types=1);

/**
 * Serves private statement files through signed links.
 *
 * Order of checks: method, link, path, range. Every bad link gets the same 403
 * and everything that cannot be served gets the same 404, so a caller learns
 * nothing about signatures, keys or files.
 */
final class Response
{
    public function __construct(
        public readonly int $status,
        public readonly array $headers,   // name => value
        public readonly \Closure $body,   // function ($out): void, writes to a stream
    ) {
    }
}

const DOWNLOAD_MAX_PATH = 512;
const DOWNLOAD_CHUNK = 65536;
const DOWNLOAD_DIGITS = '0123456789';

function handle_download(
    array $server,
    array $query,
    string $root,
    #[\SensitiveParameter] array $keys,
    int $now,
): Response {
    $method = $server['REQUEST_METHOD'] ?? null;
    if ($method !== 'GET' && $method !== 'HEAD') {
        return download_message(405, "Method Not Allowed\n", ['Allow' => 'GET, HEAD']);
    }

    if (!download_link_is_valid($query, $keys, $now)) {
        $response = download_message(403, "Forbidden\n");
    } else {
        $path = $query['f'];
        $file = download_open($root, $path);
        $response = $file === null
            ? download_message(404, "Not Found\n")
            : download_file_response($file['handle'], $file['size'], $path, $server['HTTP_RANGE'] ?? null);
    }

    return $method === 'HEAD'
        ? new Response($response->status, $response->headers, static function ($out): void {
        })
        : $response;
}

// ---- Responses --------------------------------------------------------------

/** A short text response; also adds the headers that every response carries. */
function download_message(int $status, string $text, array $headers = []): Response
{
    return new Response(
        $status,
        $headers + download_common_headers() + [
            'Content-Type' => 'text/plain; charset=utf-8',
            'Content-Length' => (string) strlen($text),
        ],
        static function ($out) use ($text): void {
            download_quietly(static fn () => fwrite($out, $text));
        },
    );
}

function download_common_headers(): array
{
    return [
        'X-Content-Type-Options' => 'nosniff',
        'Cache-Control' => 'private, no-store',
    ];
}

/** @param resource $handle */
function download_file_response($handle, int $size, string $path, mixed $rangeHeader): Response
{
    $range = download_parse_range($rangeHeader, $size);
    if ($range === false) {
        return download_message(416, "Range Not Satisfiable\n", ['Content-Range' => "bytes */$size"]);
    }

    [$first, $last] = $range ?? [0, $size - 1];
    $length = $last - $first + 1;
    $headers = download_common_headers() + [
        'Content-Type' => 'application/octet-stream',
        'Content-Length' => (string) $length,
        'Accept-Ranges' => 'bytes',
        'Content-Disposition' => download_disposition($path),
    ];
    if ($range !== null) {
        $headers['Content-Range'] = "bytes $first-$last/$size";
    }
    return new Response(
        $range === null ? 200 : 206,
        $headers,
        static function ($out) use ($handle, $first, $length): void {
            download_quietly(static fn () => download_stream($handle, $out, $first, $length));
        },
    );
}

/** Both forms of the name use only characters that cannot end or split a header. */
function download_disposition(string $path): string
{
    $slash = strrpos($path, '/');
    $name = $slash === false ? $path : substr($path, $slash + 1);
    $ascii = (string) preg_replace('/[^A-Za-z0-9._ -]/', '_', $name);
    $isUtf8 = preg_match('//u', $name) === 1;
    return sprintf(
        'attachment; filename="%s"; filename*=UTF-8\'\'%s',
        $ascii,
        rawurlencode($isUtf8 ? $name : $ascii),
    );
}

// ---- Link -------------------------------------------------------------------

function download_link_is_valid(array $query, #[\SensitiveParameter] array $keys, int $now): bool
{
    foreach (['f', 'e', 'k', 's'] as $name) {
        if (!is_string($query[$name] ?? null)) {
            return false;
        }
    }
    ['f' => $path, 'e' => $expiry, 'k' => $keyId, 's' => $signature] = $query;

    // \z, not $: the latter would also accept a newline after the digits.
    if (preg_match('/\A[0-9]{1,12}\z/', $expiry) !== 1) {
        return false;
    }
    $key = $keys[$keyId] ?? null;
    if (!is_string($key) || $key === '') {
        return false;
    }
    // Compare the encoded text. Decoding first would accept other spellings of
    // the same signature.
    $mac = hash_hmac('sha256', "GET\n$path\n$expiry\n$keyId", $key, true);
    $expected = rtrim(strtr(base64_encode($mac), '+/', '-_'), '=');
    return hash_equals($expected, $signature) && $now <= (int) $expiry;
}

// ---- File -------------------------------------------------------------------

function download_path_is_clean(string $path): bool
{
    if ($path === '' || strlen($path) > DOWNLOAD_MAX_PATH || strpbrk($path, "\\\0") !== false) {
        return false;
    }
    foreach (explode('/', $path) as $component) {
        if ($component === '' || $component[0] === '.') {
            return false;
        }
    }
    return true;
}

/**
 * Open a file below $root, or return null.
 *
 * The path can be swapped at any moment, so checking it and then opening it is
 * not enough. The file is opened first, and then the handle is compared with
 * what the resolved path names now. Only that handle is streamed; the path is
 * never opened again. The type is checked before the open as well, and the
 * open is non-blocking, because opening a pipe would otherwise hang.
 *
 * @return array{handle: resource, size: int}|null
 */
function download_open(string $root, string $path): ?array
{
    if (!download_path_is_clean($path)) {
        return null;
    }
    return download_quietly(static function () use ($root, $path): ?array {
        clearstatcache(true);
        $base = realpath($root);
        if ($base === false) {
            return null;
        }
        $resolved = realpath("$base/$path");
        // The separator keeps a sibling such as /root-evil out.
        if ($resolved === false || !str_starts_with($resolved, rtrim($base, '/') . '/')) {
            return null;
        }
        if (!is_file($resolved)) {
            return null;
        }
        $handle = fopen($resolved, 'rbn');
        if ($handle === false) {
            return null;
        }

        $opened = fstat($handle);
        clearstatcache(true);
        $current = lstat($resolved);
        $verified = $opened !== false
            && $current !== false
            && ($opened['mode'] & 0170000) === 0100000
            && $opened['dev'] === $current['dev']
            && $opened['ino'] === $current['ino']
            && realpath($resolved) === $resolved;
        if (!$verified) {
            fclose($handle);
            return null;
        }
        return ['handle' => $handle, 'size' => $opened['size']];
    });
}

/**
 * Copy $length bytes in small chunks. Stops early if the file has shrunk or
 * the output fails.
 *
 * @param resource $handle
 * @param resource $out
 */
function download_stream($handle, $out, int $first, int $length): void
{
    if (fseek($handle, $first) !== 0) {
        return;
    }
    while ($length > 0) {
        $chunk = fread($handle, min(DOWNLOAD_CHUNK, $length));
        if ($chunk === false || $chunk === '') {
            return;
        }
        $length -= strlen($chunk);
        while ($chunk !== '') {
            $written = fwrite($out, $chunk);
            if ($written === false || $written === 0) {
                return;
            }
            $chunk = substr($chunk, $written);
        }
    }
}

/**
 * Run file operations without warnings or exceptions. The @ operator is not
 * enough: an error handler that is already installed would still be called.
 */
function download_quietly(\Closure $work): mixed
{
    set_error_handler(static fn (): bool => true);
    try {
        return $work();
    } catch (\Throwable) {
        return null;
    } finally {
        restore_error_handler();
    }
}

// ---- Range ------------------------------------------------------------------

/**
 * Returns [first, last], or null to ignore the header, or false if the range
 * cannot be satisfied. Numbers may have any length, so they are scanned and
 * compared as text; a regular expression could hit its backtracking limit.
 * Whitespace anywhere in the value makes it malformed.
 *
 * @return array{int, int}|false|null
 */
function download_parse_range(mixed $header, int $size): array|false|null
{
    if (!is_string($header) || strncasecmp($header, 'bytes=', 6) !== 0) {
        return null;
    }
    $spec = substr($header, 6);
    $split = strspn($spec, DOWNLOAD_DIGITS);
    if (($spec[$split] ?? '') !== '-') {
        return null;
    }
    $from = substr($spec, 0, $split);
    $to = substr($spec, $split + 1);
    if (strspn($to, DOWNLOAD_DIGITS) !== strlen($to) || ($from === '' && $to === '')) {
        return null;
    }

    if ($from === '') {
        $count = min(download_to_int($to), $size);
        return $count === 0 ? false : [$size - $count, $size - 1];
    }
    if ($to !== '' && download_compare($from, $to) > 0) {
        return null;
    }
    $first = download_to_int($from);
    if ($first >= $size) {
        return false;
    }
    return [$first, $to === '' ? $size - 1 : min(download_to_int($to), $size - 1)];
}

/** Compare two strings of digits by value. */
function download_compare(string $a, string $b): int
{
    $a = ltrim($a, '0');
    $b = ltrim($b, '0');
    return strlen($a) <=> strlen($b) ?: strcmp($a, $b);
}

/** Convert digits to an int; values too large for one become PHP_INT_MAX. */
function download_to_int(string $digits): int
{
    $digits = ltrim($digits, '0');
    return strlen($digits) > 18 ? PHP_INT_MAX : (int) $digits;
}
<<<END>>>
<<<FILE TenantLimiter.cs>>>
using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;

namespace Meridian;

public sealed record LimiterOptions(int TotalPermits, int MaxQueuePerTenant, TimeSpan MaxWait);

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

/// <summary>Holds permits until it is disposed. Further calls to Dispose do nothing.</summary>
public sealed class Lease : IDisposable
{
    private readonly int weight;
    private TenantLimiter? owner;

    internal Lease(TenantLimiter owner, int weight)
    {
        this.owner = owner;
        this.weight = weight;
    }

    public void Dispose() => Interlocked.Exchange(ref owner, null)?.Release(weight);
}

/// <summary>Shares a fixed number of permits fairly among tenants.</summary>
/// <remarks>
/// The lock protects only the counters and queues. Creating or disposing timers, registering or
/// unregistering cancellation callbacks and completing waiters all happen outside it, because each
/// can run or wait for foreign code that may call back into the limiter and deadlock.
///
/// Removing a waiter from its queue, under the lock, decides its outcome. Whoever removes it
/// completes it, so a grant, a cancellation and a timeout can never all win.
/// </remarks>
public sealed class TenantLimiter : IAsyncDisposable
{
    // The longest delay that a .NET timer supports, about 49 days.
    private static readonly TimeSpan MaxTimerDelay = TimeSpan.FromMilliseconds(4294967294d);
    private const int LargeTable = 1024;

    private readonly Lock gate = new();
    private readonly TimeProvider time;
    private readonly int totalPermits;
    private readonly int maxQueuePerTenant;
    private readonly TimeSpan maxWait;

    // Guarded by gate. A tenant is tracked only while it has waiters.
    private readonly Dictionary<string, TenantQueue> tenants = new(StringComparer.Ordinal);
    private readonly LinkedList<TenantQueue> ring = new();
    private int available;
    private bool disposed;

    private readonly TaskCompletionSource drained =
        new(TaskCreationOptions.RunContinuationsAsynchronously);

    public TenantLimiter(LimiterOptions options, TimeProvider time)
    {
        ArgumentNullException.ThrowIfNull(options);
        ArgumentNullException.ThrowIfNull(time);
        ArgumentOutOfRangeException.ThrowIfLessThan(options.TotalPermits, 1, nameof(options));
        ArgumentOutOfRangeException.ThrowIfNegative(options.MaxQueuePerTenant, nameof(options));
        ArgumentOutOfRangeException.ThrowIfLessThan(options.MaxWait, TimeSpan.Zero, nameof(options));

        this.time = time;
        totalPermits = options.TotalPermits;
        maxQueuePerTenant = options.MaxQueuePerTenant;
        maxWait = options.MaxWait < MaxTimerDelay ? options.MaxWait : MaxTimerDelay;
        available = totalPermits;
    }

    public int AvailablePermits
    {
        get
        {
            lock (gate)
            {
                return available;
            }
        }
    }

    /// <summary>The number of tenants with at least one waiter.</summary>
    public int TrackedTenants
    {
        get
        {
            lock (gate)
            {
                return ring.Count;
            }
        }
    }

    /// <summary>
    /// Argument errors are thrown at once; every other failure is reported by the returned task.
    /// </summary>
    public ValueTask<Lease> AcquireAsync(
        string tenant, int weight, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(tenant);
        ArgumentOutOfRangeException.ThrowIfLessThan(weight, 1);
        ArgumentOutOfRangeException.ThrowIfGreaterThan(weight, totalPermits);

        Waiter? waiter = null;
        lock (gate)
        {
            if (disposed)
            {
                return ValueTask.FromException<Lease>(DisposedError());
            }

            if (cancellationToken.IsCancellationRequested)
            {
                return ValueTask.FromCanceled<Lease>(cancellationToken);
            }

            if (ring.Count == 0 && weight <= available)
            {
                available -= weight;
            }
            else
            {
                tenants.TryGetValue(tenant, out TenantQueue? queue);
                if ((queue?.Waiters.Count ?? 0) >= maxQueuePerTenant)
                {
                    return ValueTask.FromException<Lease>(new LimiterRejectedException());
                }

                if (maxWait == TimeSpan.Zero)
                {
                    return ValueTask.FromException<Lease>(new TimeoutException());
                }

                waiter = Enqueue(queue ?? Track(tenant), weight, cancellationToken);
            }
        }

        // The fast path needs no timer and no registration.
        if (waiter is null)
        {
            return new ValueTask<Lease>(new Lease(this, weight));
        }

        Arm(waiter);
        return new ValueTask<Lease>(waiter.Task);
    }

    /// <summary>Fails all waiters, then completes once every lease has been returned.</summary>
    public ValueTask DisposeAsync()
    {
        Waiter? first = null;
        bool isDrained;
        lock (gate)
        {
            disposed = true;
            while (ring.First is { } node && node.Value.Waiters.Last is { } last)
            {
                Remove(last.Value);
                last.Value.Next = first;
                first = last.Value;
            }

            isDrained = available == totalPermits;
        }

        while (first is not null)
        {
            Waiter waiter = first;
            first = waiter.Next;
            Disarm(waiter);
            waiter.TrySetException(DisposedError());
        }

        if (isDrained)
        {
            drained.TrySetResult();
        }

        return new ValueTask(drained.Task);
    }

    internal void Release(int weight)
    {
        Waiter? granted;
        bool isDrained;
        lock (gate)
        {
            available += weight;
            granted = Pump();
            isDrained = disposed && available == totalPermits;
        }

        Deliver(granted);
        if (isDrained)
        {
            drained.TrySetResult();
        }
    }

    private static ObjectDisposedException DisposedError() => new(nameof(TenantLimiter));

    // ---- Queues. Every method in this section requires the lock. ----

    /// <summary>
    /// The whole fairness rule. Only the oldest waiter of the front tenant is considered. If it
    /// fits, it is granted and its tenant goes to the back of the ring; if not, nobody overtakes
    /// it. Returns the granted waiters, linked through Next.
    /// </summary>
    private Waiter? Pump()
    {
        Waiter? first = null;
        Waiter? last = null;
        while (ring.First is { } node
            && node.Value.Waiters.First is { } oldest
            && oldest.Value.Weight <= available)
        {
            Waiter waiter = oldest.Value;
            available -= waiter.Weight;
            Remove(waiter);
            if (node.List is not null)
            {
                ring.Remove(node);
                ring.AddLast(node);
            }

            if (last is null)
            {
                first = waiter;
            }
            else
            {
                last.Next = waiter;
            }

            last = waiter;
        }

        return first;
    }

    private TenantQueue Track(string tenant)
    {
        var queue = new TenantQueue(tenant);
        tenants.Add(tenant, queue);
        ring.AddLast(queue.RingNode);
        return queue;
    }

    private Waiter Enqueue(TenantQueue queue, int weight, CancellationToken cancellationToken)
    {
        var waiter = new Waiter(this, queue, weight, cancellationToken);
        queue.Waiters.AddLast(waiter.Node);
        return waiter;
    }

    /// <summary>Takes constant time, wherever the waiter stands in its queue.</summary>
    private void Remove(Waiter waiter)
    {
        TenantQueue queue = waiter.Queue;
        queue.Waiters.Remove(waiter.Node);
        if (queue.Waiters.Count > 0)
        {
            return;
        }

        ring.Remove(queue.RingNode);
        tenants.Remove(queue.Tenant);
        if (tenants.Count == 0 && tenants.Capacity > LargeTable)
        {
            tenants.TrimExcess(); // a dictionary never shrinks by itself
        }
    }

    // ---- Waiters. Every method in this section runs outside the lock. ----

    /// <summary>Starts the timeout and the cancellation callback of a queued waiter.</summary>
    private void Arm(Waiter waiter)
    {
        ITimer? timer = null;
        CancellationTokenRegistration registration = default;
        try
        {
            timer = time.CreateTimer(
                static state => Expire((Waiter)state!), waiter, maxWait, Timeout.InfiniteTimeSpan);
            registration = waiter.CancellationToken.UnsafeRegister(
                static state => Cancel((Waiter)state!), waiter);
        }
        catch (Exception error)
        {
            if (TryLeave(waiter))
            {
                waiter.TrySetException(error);
            }
        }

        bool queued;
        lock (gate)
        {
            queued = waiter.IsQueued;
            if (queued)
            {
                waiter.Timer = timer;
                waiter.Registration = registration;
            }
        }

        // The waiter may already have been completed by a thread that could not see these two.
        if (!queued)
        {
            registration.Unregister();
            timer?.Dispose();
        }
    }

    /// <summary>Unregister, unlike Dispose, does not wait for a running callback.</summary>
    private static void Disarm(Waiter waiter)
    {
        waiter.Registration.Unregister();
        waiter.Timer?.Dispose();
    }

    private static void Expire(Waiter waiter)
    {
        if (waiter.Owner.TryLeave(waiter))
        {
            waiter.TrySetException(new TimeoutException());
        }
    }

    private static void Cancel(Waiter waiter)
    {
        if (waiter.Owner.TryLeave(waiter))
        {
            waiter.TrySetCanceled(waiter.CancellationToken);
        }
    }

    /// <summary>
    /// Takes a waiter out of its queue and grants those behind it that now fit. Returns false if
    /// its outcome was already decided.
    /// </summary>
    private bool TryLeave(Waiter waiter)
    {
        Waiter? granted;
        lock (gate)
        {
            if (!waiter.IsQueued)
            {
                return false;
            }

            Remove(waiter);
            granted = Pump();
        }

        Disarm(waiter);
        Deliver(granted);
        return true;
    }

    private void Deliver(Waiter? granted)
    {
        while (granted is not null)
        {
            Waiter waiter = granted;
            granted = waiter.Next;
            Disarm(waiter);
            waiter.TrySetResult(new Lease(this, waiter.Weight));
        }
    }

    private sealed class TenantQueue
    {
        public TenantQueue(string tenant)
        {
            Tenant = tenant;
            RingNode = new LinkedListNode<TenantQueue>(this);
        }

        public string Tenant { get; }

        public LinkedList<Waiter> Waiters { get; } = new();

        public LinkedListNode<TenantQueue> RingNode { get; }
    }

    /// <summary>Continuations run asynchronously, so never inside another caller's Dispose.</summary>
    private sealed class Waiter : TaskCompletionSource<Lease>
    {
        public Waiter(
            TenantLimiter owner, TenantQueue queue, int weight, CancellationToken cancellationToken)
            : base(TaskCreationOptions.RunContinuationsAsynchronously)
        {
            Owner = owner;
            Queue = queue;
            Weight = weight;
            CancellationToken = cancellationToken;
            Node = new LinkedListNode<Waiter>(this);
        }

        public TenantLimiter Owner { get; }

        public TenantQueue Queue { get; }

        public int Weight { get; }

        public CancellationToken CancellationToken { get; }

        public LinkedListNode<Waiter> Node { get; }

        /// <summary>Read under the lock. Once false, it stays false.</summary>
        public bool IsQueued => Node.List is not null;

        public CancellationTokenRegistration Registration { get; set; }

        public ITimer? Timer { get; set; }

        /// <summary>Links waiters that left the queue together.</summary>
        public Waiter? Next { get; set; }
    }
}
<<<END>>>
<<<FILE DECISIONS.md>>>
# Decisions

## Declined notes

- **Task 6, Support (log the whole request):** breaks B1. Failed attempts log only host, attempt, status, error category and body size. To replay, send the event through `Deliver` again, which signs afresh.
- **Task 9, Platform (`meridian_app` owns the schema):** breaks B4; an owner can switch off row security. `meridian_owner` owns everything, and the app gets three functions and one view. Migrations run as `meridian_owner`.
- **Task 11, Support (`X-Debug-Signature`):** breaks B1 and would let anyone forge links. Every bad link gets the same 403; support recomputes signatures offline.

The Task 5 and Task 10 notes are implemented.

## Assumptions

- **5:** An overflow `INVALID` is not remembered, and waiting duplicates run again. State is in memory only. After three failed tries, a transfer between busy accounts holds one while awaiting the other.
- **6:** A `Resolve` error is a retryable network error. An empty answer or a zoned literal is `ErrBlocked`. Host names are ASCII. Each attempt dials one checked address. `Now` only dates signatures; TLS uses the real clock. Response headers over 64 KiB are an error, not retried. An undecodable gzip body is an error, retried only for 502, 503 or 504. Receivers may see duplicates.
- **7:** A bigint string over 40 characters is `type`. A tag value counts towards depth.
- **9:** Direct inserts may invent transfer ids, so there is no foreign key on them, but their accounts must exist. Only `post_transfer` enforces overdrafts. The 3,660-day limit counts both ends. The database locale decides what is blank. Names and keys over 255 characters are `MD004`. Deadlock freedom holds per `post_transfer` call, not for transactions with several.
- **10:** The C library's `read` is callable from COBOL.
- **11:** Empty path components give 404. Empty keys count as unknown.
- **12:** `MaxQueuePerTenant` 0 is legal, a negative `MaxWait` is an argument error, and waits are capped at 49 days.

## Verification

Nothing here was compiled or run. Time and memory limits are design targets, not measurements. The tightest are 10 MB of formulas in Python and millions of tiny documents in Node.
<<<END>>>