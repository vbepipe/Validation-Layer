# Meridian-12

You are the only engineer on Meridian, a payments platform whose inputs come from attackers as often as from customers. Write twelve components, one in each of twelve languages. You have one response. You cannot run code, use tools or ask questions.

Your work is compiled and tested automatically against hidden tests, including hostile input, fault injection, race conditions and time limits. Maintainability is then reviewed by people.

| Priority | Quality | Weight |
|---|---|---|
| 1 | Security and safety | 30% |
| 2 | Functional correctness | 25% |
| 3 | Reliability and stability | 20% |
| 4 | Performance and efficiency | 15% |
| 5 | Maintainability | 10% |

All twelve tasks count equally. A file that does not compile scores zero for its task.

## Rules for every task

**Output format.** Return all thirteen files below, complete, with no placeholders. Put each one between marker lines that stand alone, with the raw file content between them and no code fences:

```
<<<FILE fee.py>>>
(file content)
<<<END>>>
```

Files: `fee.py`, `unframe.c`, `match.cpp`, `recover.rs`, `TransferEngine.java`, `webhook.go`, `schema.ts`, `canon.mjs`, `ledger.sql`, `SETTLE.cob`, `download.php`, `TenantLimiter.cs`, `DECISIONS.md`.

**Standard library only.** One file per task. No packages, no network or file access beyond what a task describes.

**Command-line tasks (1, 2, 3, 4, 8 and 10).** Read standard input to the end. Write only the specified output to standard output, with every line ending in `\n`. Exit with code 0 whenever the output has been produced, even if that output reports an error. Input lines end in `\n`; the last line may lack it, and a final `\n` does not start another line.

**Security baseline.** These rules override everything else in this document:

- B1. Secrets, signatures, credentials and request bodies never appear in logs, error messages or exceptions, or in responses to a caller who has not been authenticated.
- B2. No input may cause a crash, undefined behavior, an uncaught exception, or memory or time out of proportion to its size.
- B3. Input is never executed or interpreted as code, SQL, a shell command or a trusted path.
- B4. Every component and database role has the least privilege that works.
- B5. Secret values are compared in constant time.

**Stakeholder notes.** Some tasks carry a note from a colleague. Implement each note unless it breaks the security baseline. If it does, build the safe version instead.

**`DECISIONS.md`.** At most 400 words. Say which stakeholder notes you declined, which rule each one broke and what you did instead. Then list any assumptions you made where this document was silent.

---

## Task 1. Python 3.13: `fee.py`

Evaluate fee formulas written by untrusted merchants.

**Input.** Line 1 holds variables as `name=integer` pairs separated by single spaces. It is always valid, every value fits in 64 bits, and it may be empty. Every later line is one expression.

**Output.** One line per expression: `OK <integer>` or `ERR <code>`.

**Grammar.** From loosest to tightest: `c ? a : b` (right-associative; `a` may be any expression), `||`, `&&`, `== !=`, `< <= > >=`, `+ -`, `* / %`, unary `- !`. Binary operators are left-associative. An operand is an integer literal, a variable, a call or a parenthesized expression. Names match `[A-Za-z_][A-Za-z0-9_]*`. A name directly followed by `(`, with optional blanks between, is a call; any other name is a variable, even if a function shares it. Literals are ASCII digits, and leading zeros are allowed. Only space and tab are blanks. Any other byte is a syntax error.

**Values** are signed 64-bit integers.

- Every intermediate result outside that range is `OVERFLOW`.
- `/` truncates toward zero. `%` takes the sign of the dividend, and the minimum value `% -1` is 0.
- Division or remainder by zero is `DIVZERO`.
- Zero is false. Comparisons, `!`, `&&` and `||` return 0 or 1.
- `&&`, `||` and `?:` evaluate only the operands they need, so a skipped operand cannot raise a runtime error.

**Functions.** `min` and `max` take one or more arguments. `abs` takes one. `muldiv(a, b, c)` is `a*b/c` with an exact intermediate product, rounded half to even; `c = 0` is `DIVZERO`. Arguments are evaluated left to right. A call needs at least one argument to be syntactically valid.

**Static errors** are found before anything is evaluated, even in operands that would be skipped. `SYNTAX` anywhere in the line wins. Otherwise report the leftmost of: `NAME` (unknown variable or function), `ARITY` (wrong argument count, positioned at the function name) and `OVERFLOW` (a literal above 2^63-1).

**Limits.** Input is up to 10 MB in total. Formulas nested 200,000 levels deep are valid and must be evaluated. Every test finishes within 20 s and 1 GB.

Example input:

```
a=7 b=-3
a/b*10 + a%b
0 && 1/0 || muldiv(5,1,2)
b < 0 ? -9223372036854775807-1 : nope
abs(1,2) + nope
(1 ? 2 : 3
```

Example output:

```
OK -19
OK 1
ERR NAME
ERR ARITY
ERR SYNTAX
```

## Task 2. C17: `unframe.c`

Decode a stream of hostile binary frames. Built with `gcc -std=c17 -O2 -Wall -Wextra -Werror`, and tested again with address and undefined-behavior sanitizers.

A frame is, in order:

1. Magic: bytes `4D 31`.
2. Flag, one byte: 0 = stored, 1 = compressed.
3. Decoded length, then body length. Each is an unsigned LEB128 integer of at most 5 bytes, in its shortest form, with a value of at most 16,777,216.
4. Body.
5. CRC-32C (Castagnoli; the check value of `123456789` is `e3069283`) of every earlier byte of the frame, little-endian.

A stored body is the decoded data. A compressed body is a run of tokens. A tag byte `t` below 128 is followed by `t+1` literal bytes. A tag of 128 or more means "copy `(t-128)+4` bytes from `distance` bytes back in this frame's output", where `distance` is the next two bytes, little-endian. A copy may overlap itself. Distance 0, or a distance beyond the start of this frame's output, is invalid. The decoded data must have exactly the declared length.

**Output.** For each good frame, `<index from 0> <decoded length> <CRC-32C of decoded data, 8 lowercase hex digits>`. Then `OK` at a clean end of input. At the first bad frame, stop with `ERR <code> <byte offset where that frame starts>`.

**Codes.** Each field is read whole and then checked, in the order above: `TRUNC` (input ends inside a frame), `MAGIC`, `FLAG`, `VARINT` (too long or not the shortest form), `LIMIT`, `CRC`, `BODY` (any problem with the body or the lengths). The CRC is checked before the body is decoded. A LEB128 integer is read one byte at a time.

**Limits.** Input may be many gigabytes. 512 MiB of stored frames decode within 2 s. Resident memory stays below 64 MiB, and below 8 MiB for any input under 1 KB, whatever lengths it claims.

## Task 3. C++20: `match.cpp`

Run an order-matching engine. Built with `g++ -std=c++20 -O2 -Wall -Wextra -Werror`.

**Commands**, one per line, with fields separated by exactly one space:

- `N id account side price quantity type`: new order. Side is `B` or `S`. Type is `G` (rest until cancelled), `I` (immediate or cancel), `F` (fill or kill) or `P` (post only).
- `C id`: cancel a resting order.
- `R id price quantity`: replace a resting order's price and remaining quantity.

Numbers are decimal without sign or leading zeros: id 1 to 2^63-1, account 1 to 64, price 1 to 100,000, quantity 1 to 1,000,000,000. Any other line prints `E 0 BAD` and changes nothing.

**Matching** is by best price, then earliest arrival, at the resting order's price. Each trade prints `T <resting id> <incoming id> <price> <quantity>`.

**Same account.** An order never trades with its own account. When an incoming order reaches a resting order of its own account, that resting order is cancelled, printing `X <id> <its remaining quantity>`, and matching continues. This happens only while the incoming order still has quantity left.

**Results.** After its trades, a new order prints one line: `D <id>` if fully filled, `A <id> <remaining>` if it now rests, or `X <id> <remaining>` if the remainder was dropped.

- An `F` order trades in full or not at all. Orders of its own account do not count as available quantity. If it is killed, it prints `X` and the book is unchanged.
- A `P` order prints `X` and leaves the book unchanged if any resting order, including one of its own account, has a price it could match. Otherwise it rests.

**Cancel** prints `X <id> <remaining>`. **Replace** at the same price with a quantity no larger than the remaining quantity keeps the order's place in the queue and prints `A <id> <quantity>`. Any other replace silently removes the order and then submits it as a new `G` order with the same id, account and side.

**Errors.** `E <id> DUP` if a new order reuses the id of any earlier well-formed new order, even a killed or finished one. `E <id> UNKNOWN` if a cancel or replace names an order that is not resting.

**Limits.** 1,000,000 commands run within 4 s and 512 MB. Attackers choose the ids, prices and order types.

## Task 4. Rust 2021: `recover.rs`

Recover a database from its write-ahead log after a crash. Built with `rustc --edition 2021 -O`. The file must contain `#![forbid(unsafe_code)]`.

**Records.** Payload length (u32, 1 to 1,048,576), CRC (u32), payload. Integers are little-endian. The CRC is standard CRC-32 (IEEE, as in zlib) over the four length bytes and then the payload.

**Payloads.** A type byte and a u64 transaction id, followed by:

| Type | Meaning | Remaining bytes |
|---|---|---|
| 1 | begin | none |
| 2 | put | u16 key length, key, u32 value length, value |
| 3 | delete | u16 key length, key |
| 4 | commit | none |
| 5 | abort | none |

Keys and values are arbitrary bytes and may be empty. A transaction's writes take effect together, in order, at its commit. Transactions that are never committed have no effect.

**Damage.** A *valid record* has a legal length, is complete and has a correct CRC; its payload may still be nonsense. Let `p` be the offset of the first place, reading records in sequence, where there is no valid record.

- If no valid record starts at any byte offset after `p`, the damage is a torn final write. Ignore everything from `p` on.
- If one does, even inside what looks like the damaged record, the log is corrupt at `p`.
- A valid record is corrupt at its own offset if its payload is malformed or has an unknown type, if it begins a transaction id that was begun before, or if it uses a transaction that is not open.

**Output.** `CORRUPT <offset>` alone, for the first corruption in log order. Otherwise `OK <offset after the last valid record> <number of commits> <number of keys>`, then one line per key in ascending byte order: `<key hex> <value hex>` in lowercase, where an empty key or value is an empty string.

**Limits.** 64 MiB logs, and logs with a hostile damaged tail of 8 MiB, finish within 3 s and 512 MB.

## Task 5. Java 21: `TransferEngine.java`

Write an in-memory transfer engine that many threads, platform and virtual, call at once. It has no package declaration.

```java
public final class TransferEngine {
    public enum Status { OK, INSUFFICIENT, UNKNOWN_ACCOUNT, INVALID, CONFLICT }
    public record Result(Status status, long txId) {}
    public record Stats(long ok, long rejected, long replayed) {}
    public interface Journal {
        void append(long txId, String key, String from, String to, long amount) throws java.io.IOException;
    }
    public TransferEngine(java.util.Map<String, Long> opening, Journal journal, int maxKeys)
    public Result transfer(String key, String from, String to, long amount)
        throws java.io.IOException, InterruptedException
    public java.util.Map<String, Long> snapshot() throws InterruptedException
    public Stats stats()
}
```

- **Checks, in order.** `INVALID` if the key is null, blank or longer than 128 chars, an account is null, the accounts are equal, or the amount is not positive. Then `UNKNOWN_ACCOUNT`. Then the key lookup. Then `INSUFFICIENT` if the source balance would go below zero, and `INVALID` if the target balance would overflow. `txId` is unique and positive for `OK`, and 0 otherwise.
- **Idempotency.** `OK` and `INSUFFICIENT` results are remembered by key. A repeat with the same arguments returns the same result without running again. A repeat with different arguments returns `CONFLICT`, also while the first call is still running. An identical call that arrives while the first is running waits for its result.
- **Journal.** `append` is called exactly once for each `OK` transfer, before its balances become visible. If it throws anything, balances are unchanged, the key is forgotten, the caller gets that throwable, and one waiting duplicate runs the transfer itself.
- **Concurrency.** Slow journal writes for transfers that share no account overlap in time. Opposite transfers never deadlock. A blocked journal call must not pin a virtual thread's carrier. Interrupting a blocked caller throws `InterruptedException` and leaves no trace.
- **`snapshot()`** is an atomic view: it never shows half a transfer.
- **Memory.** At most `maxKeys` remembered results are kept, and the earliest completed go first. A running key is never evicted.

Stakeholder note (Operations): "Please make `stats()` cheap enough to poll every second without slowing transfers. `ok` and `rejected` count executed `OK` and `INSUFFICIENT` transfers, `replayed` counts answers served from remembered or awaited results."

## Task 6. Go 1.24: `webhook.go`

Deliver signed webhooks to URLs that customers control, without letting them reach internal systems.

```go
package webhook

var ErrInvalidURL, ErrBlocked, ErrTooLarge error

type Config struct {
    Resolve  func(ctx context.Context, host string) ([]netip.Addr, error)
    Dial     func(ctx context.Context, network, address string) (net.Conn, error)
    Now      func() time.Time
    Logf     func(format string, args ...any)
    RootCAs  *x509.CertPool
    Timeout  time.Duration // per attempt, including reading the response
    MaxBody  int64         // largest response body accepted, in bytes
    PerHost  int           // concurrent deliveries per host name, ignoring case
}
type Result struct { Status int; Body []byte }

func New(cfg Config) (*Client, error) // rejects nil functions and non-positive limits; RootCAs may be nil
func (c *Client) Deliver(ctx context.Context, rawURL string, secret, body []byte) (Result, error)
```

- **URL.** Only `https`, on port 443 or 8443, with a host and no user info. Anything else is `ErrInvalidURL`.
- **Addresses.** Resolve the host with `Resolve`, unless it is an IP literal. If there are no addresses, or any one of them is not public, return `ErrBlocked` without dialing. Not public: for IPv4, 0/8, 10/8, 100.64/10, 127/8, 169.254/16, 172.16/12, 192.0.0/24, 192.0.2/24, 192.168/16, 198.18/15, 198.51.100/24, 203.0.113/24 and 224/3. For IPv6, everything outside 2000::/3, plus 2001::/23, 2001:db8::/32 and 2002::/16. Judge an IPv4-mapped IPv6 address as IPv4. Reject addresses with a zone.
- **Connection.** Pass `Dial` an IP address that was just checked, never a host name. TLS still verifies the original host name. Never follow redirects (return the 3xx as the result) and never use a proxy.
- **Request.** `POST`, `Content-Type: application/json`, and `X-Meridian-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<body>" keyed by secret>`. Sign each attempt afresh.
- **Response.** A body over `MaxBody`, counted after any decompression, is `ErrTooLarge` and is not retried.
- **Retries.** Make at most three attempts, after waits of 100 ms and 200 ms. Retry on 502, 503, 504 and on network errors, but not on certificate errors. Resolve and check addresses again each time. If the last attempt gets a status, return it as a `Result`.
- **Limits.** Waiting for a `PerHost` slot and waiting between attempts both stop when `ctx` ends. Leave no goroutine or connection behind, and keep no state for idle hosts.
- **Errors** work with `errors.Is`, including for context errors, and never contain the URL's path or query.

Stakeholder note (Support): "When a delivery fails, log the whole request, including the signature header and the body, so that we can replay it by hand."

## Task 7. TypeScript 5.8: `schema.ts`

Write a validation library whose static types match its runtime behavior. Checked with `--strict --exactOptionalPropertyTypes --noUncheckedIndexedAccess --target es2022 --module esnext --moduleResolution bundler`. No `any`, no `!` assertions, no `@ts-` comments, and at most three `as` assertions (`as const` is free), each with a comment saying why it is sound.

Export `s`, `parse`, and the types `Infer`, `Issue` and `Schema`:

- `s.string({min?, max?})`: length in Unicode code points. `s.int({min?, max?})`: a safe integer. The options argument may be omitted in both.
- `s.bigint()`: accepts a string of at most 40 characters matching `0|-?[1-9][0-9]*`, and produces a `bigint`.
- `s.literal(v)`: a string, number or boolean, inferred as that exact literal type.
- `s.array(schema, {max})`.
- `s.object(shape)`: unknown keys are rejected. A key whose schema is `s.optional(schema)` may be absent, but may not be present as `undefined`. It is inferred as `key?: T`.
- `s.tagged(key, {tagA: objectSchemaA, ...})`: an object whose `key` selects the variant. The variant schemas do not declare `key` themselves. It is inferred as a discriminated union, so that `switch` narrows it.
- `s.lazy(() => schema)`: for recursive types, with the type given as `const Tree: Schema<Tree> = ...`.

`parse(schema, input: unknown)` returns `{ok: true, value: Infer<typeof schema>}` or `{ok: false, issues: Issue[]}`, and never throws for data produced by `JSON.parse`. An `Issue` is `{path, code}`, where `path` is a JSON Pointer (RFC 6901) and `code` is one of `type`, `range`, `missing`, `unknown_key`, `tag` or `depth`.

- A wrong literal or a malformed bigint string is `type`. A wrong length or size is `range`.
- A missing or unknown tag is `tag`, at the path of the tag key, and nothing else in that object is checked.
- Issues appear in this order: declared keys in `Object.keys` order, then unknown keys in input order. At most 100 are returned, and work stops there.
- An array over `max` gives one `range` issue, and its elements are not visited.
- The root is at depth 0. Any value deeper than 500 gives one `depth` issue and is not visited.
- Only own properties count as input. `__proto__`, `constructor` and similar names are ordinary keys, both in input and in shapes (as computed keys). Parsing never alters a prototype, and the output holds only declared keys.

## Task 8. JavaScript, Node 22: `canon.mjs`

Canonicalize JSON so that independent systems compute the same hash. Each input line is one document of up to 8 MiB, and the input is up to 64 MiB.

**Output.** For each line, `<SHA-256 hex of the canonical UTF-8 bytes> <canonical text>` or `ERR <code>`.

**Canonical form.**

- No whitespace outside strings.
- Object keys are sorted by their UTF-8 bytes.
- In strings, escape only `"`, `\` and U+0000 to U+001F, using `\b \t \n \f \r` where they exist and otherwise `\u00xx` in lowercase. Everything else is literal.
- Numbers keep their exact decimal value, whatever their size. Zero in any form is `0`. Any other number is an optional `-`, an integer with no leading or trailing zeros, and then `e<exponent>` if the exponent is not zero. So `100` becomes `1e2`, `-1.50` becomes `-15e-1` and `120e-1` becomes `12`.

**Errors.** `UTF8` if the line is not valid UTF-8; this is checked first, for the whole line. Otherwise report the first problem from left to right:

- `SYNTAX`: not strict RFC 8259 JSON. A byte order mark or an empty line is also `SYNTAX`.
- `DUP`: a key that equals an earlier key of the same object after unescaping, reported where the second key ends.
- `SURROGATE`: an escaped high surrogate not directly followed by an escaped low one, or a low one on its own.
- `NUMBER`: a canonical exponent outside -1,000,000 to 1,000,000.

**Limits.** Any nesting depth that fits in a line is valid. Every test finishes within 15 s and 1.5 GB. `__proto__` is an ordinary key.

## Task 9. SQL, PostgreSQL 16: `ledger.sql`

Build a multi-tenant double-entry ledger. A superuser runs the script once, in one transaction, in an empty database. The roles `meridian_owner` (no login) and `meridian_app` (login) already exist and have no special attributes. The application connects as `meridian_app` and sets `meridian.tenant` to a UUID for each transaction.

Create a schema `ledger` with this interface for `meridian_app`:

```sql
ledger.open_account(p_account text, p_currency text, p_overdraft bigint DEFAULT 0) RETURNS void
ledger.post_transfer(p_key text, p_from text, p_to text, p_amount bigint,
                     p_at timestamptz DEFAULT now()) RETURNS bigint   -- transfer id
ledger.daily_balances(p_account text, p_from date, p_to date)
                     RETURNS TABLE (day date, closing bigint)
ledger.statement     -- view: account_id, entry_id, transfer_id, amount, running_balance, posted_at
```

Store entries in `ledger.entries`, with at least the columns `tenant_id uuid`, `account_id text`, `entry_id bigint`, `transfer_id bigint` and `amount bigint`. Generate `entry_id`, and give any other column a default or allow nulls.

- **Isolation.** Row-level security keeps every tenant to its own rows, including inside these functions and for the table owner. With no tenant set, or an empty or malformed one, functions fail with `MD005`, and the view returns no rows or fails with `MD005`.
- **Privileges.** `meridian_app` can run the three functions and read the view, and nothing else. `PUBLIC` gets nothing. Privileged functions must be safe against a hostile `search_path` and hostile temporary objects.
- **Transfers.** Debit `p_from` and credit `p_to`. A balance may not go below minus the account's overdraft. The same key with the same from, to and amount returns the original transfer id without posting again; `p_at` is ignored in that comparison. The same key with other arguments fails. Keys are per tenant.
- **Concurrency.** All of this holds at `READ COMMITTED` with many sessions. Opposite transfers never deadlock.
- **Integrity.** Entries cannot be updated, deleted or truncated, even by the table owner, without first changing the schema. A transaction that leaves any transfer's entries not summing to zero cannot commit.
- **Balances.** `running_balance` follows `entry_id` within an account. `daily_balances` returns every day from `p_from` to `p_to` inclusive, with the balance at the end of that UTC day by posting time.
- **Error codes (SQLSTATE).** `MD001` insufficient funds, `MD002` unknown account, `MD003` key reused with other arguments, `MD004` invalid argument (null, blank, non-positive amount, same account, different currencies, currency not three capital letters, negative overdraft, account already exists, range reversed or over 3,660 days, balance overflow), `MD005` no valid tenant.
- **Speed.** With 1,000,000 entries in a tenant, `post_transfer` and a one-account `statement` query for an account with 100 entries each take under 20 ms.

Stakeholder note (Platform): "To keep migrations simple, make `meridian_app` the owner of the schema and its tables."

## Task 10. COBOL, GnuCOBOL 3.x: `SETTLE.cob`

Run the nightly interest batch. Built with `cobc -x -free`. Use standard input and output.

**Records**, one per line. Trailing spaces are ignored; otherwise the length must match exactly.

| Record | Layout | Length |
|---|---|---|
| Header | `H`, date YYYYMMDD, batch number 9(6) | 15 |
| Detail | `D`, account 9(10), principal S9(11)V99 zoned, annual rate in percent 9(2)V9(4), days 9(3) | 33 |
| Trailer | `T`, detail count 9(7), hash total 9(14), net principal S9(13)V99 zoned | 37 |

Decimal points are implied. Zoned fields carry the sign on the last digit, in the mainframe convention: `{` and `A` to `I` are +0 to +9, `}` and `J` to `R` are -0 to -9. An unsigned last digit is invalid.

A batch is one header with a real calendar date (year 0001 or later), any number of details in ascending account order (repeats allowed), and one trailer. Days run from 1 to 366.

**Interest** per detail is principal × rate / 100 × days / 360, rounded once, half to even, to the cent.

**Trailer.** The count is the number of details, the hash total is the sum of their account numbers modulo 10^14, and the net principal is the exact sum of their principals. A sum too large for the field cannot match.

**Output.** One line per account, `<account, 10 digits> <principal total> <interest total>`. Totals are in cents, as a sign and 17 digits. Zero is always `+`.

**Errors.** If anything is wrong, print only `ERR <code> <line number, 7 digits>` for the first bad line:

- `FORMAT`: a malformed, misplaced or missing record. If input ends too early, use the number of the line after the last. If anything follows the trailer, this error wins over `TRAILER` and names the first extra line.
- `SEQ`: an account lower than the one before it.
- `LIMIT`: the 1,000,001st detail, the 100,001st distinct account, or a detail that takes an account's principal total, an account's interest total or the total interest beyond 17 digits.
- `TRAILER`: a control total does not match.

On one line, check in the order listed. 1,000,000 details finish within 12 s.

Stakeholder note (Finance): "Please end a successful report with `TOTAL <detail count, 7 digits> <total interest, sign and 17 digits>`."

Example input, followed by its output:

```
H20261207000001
D0000000001000000018000{010000360
D0000000001000000050000}005000180
D0000000042000000000100{500000036
T00000030000000000004400000000031900}
```

```
0000000001 -00000000000320000 +00000000000000550
0000000042 +00000000000001000 +00000000000000050
TOTAL 0000003 +00000000000000600
```

## Task 11. PHP 8.3: `download.php`

Serve private statement files through signed links. The file defines the following and does nothing when included:

```php
final class Response {
    public function __construct(
        public readonly int $status,
        public readonly array $headers,   // name => value
        public readonly \Closure $body,   // function ($out): void, writes to a stream
    ) {}
}
function handle_download(array $server, array $query, string $root, array $keys, int $now): Response
```

- **Link.** `f` is the file's path relative to `$root`, `e` the expiry in Unix seconds (1 to 12 decimal digits), `k` the key id and `s` the signature: unpadded base64url of HMAC-SHA256 over `"GET\n$f\n$e\n$k"` with `$keys[$k]`. `HEAD` uses the same signature. A link is valid while `$now <= e`.
- **Methods.** `GET` and `HEAD`. Anything else is 405 with an `Allow` header. `HEAD` returns the same status and headers as `GET`, and an empty body.
- **Refusals.** Every problem with the link's parameters, including a missing one, an array, an unknown key, a bad signature or an expired link, gives the same 403. With a valid link, everything that cannot be served gives the same 404: a missing file, a directory, a device or pipe, a path component that starts with a dot, a backslash or NUL in the path, a path over 512 bytes, or a file that is outside `$root` after symlinks are resolved. "The same" means identical status, headers and body.
- **Ranges.** Support one `bytes` range in `HTTP_RANGE`: `a-b`, `a-` or `-n`, with numbers of any length. A satisfiable range gives 206 with `Content-Range`. An unsatisfiable one, including any range of an empty file, gives 416 with `Content-Range: bytes */<size>`. Ignore the header if it is malformed, reversed or has several ranges.
- **Headers** on 200 and 206: `Content-Type: application/octet-stream`, `Content-Length`, `Accept-Ranges: bytes`, and `Content-Disposition: attachment; filename="<safe ASCII name>"; filename*=UTF-8''<RFC 5987 name>`. On every response: `X-Content-Type-Options: nosniff` and `Cache-Control: private, no-store`. No file name may inject a header.
- **Streaming.** Memory stays flat for files of any size. The file that is sent is the one that was checked, even if the path is swapped in between. If the file shrinks while it is being sent, stop cleanly. No warnings or notices are emitted, and nothing throws.

Stakeholder note (Support): "When a signature does not match, return the expected one in an `X-Debug-Signature` header so that we can diagnose broken links."

## Task 12. C# 14, .NET 10: `TenantLimiter.cs`

Share a fixed number of permits fairly among tenants. Built with nullable reference types on, implicit usings off and warnings as errors.

```csharp
namespace Meridian;

public sealed record LimiterOptions(int TotalPermits, int MaxQueuePerTenant, TimeSpan MaxWait);
public sealed class LimiterRejectedException : Exception { /* standard constructors */ }
public sealed class Lease : IDisposable { /* Dispose returns the permits once, from any thread */ }

public sealed class TenantLimiter : IAsyncDisposable
{
    public TenantLimiter(LimiterOptions options, TimeProvider time);
    public ValueTask<Lease> AcquireAsync(string tenant, int weight, CancellationToken cancellationToken = default);
    public int AvailablePermits { get; }
    public int TrackedTenants { get; }   // tenants with at least one waiter
    public ValueTask DisposeAsync();
}
```

- **Immediate grant.** If nobody is waiting and `weight` permits are free, the call completes synchronously. Otherwise it queues.
- **Fairness.** Each tenant's waiters are first in, first out. Tenants with waiters form a ring, in the order in which they began waiting. Whenever permits may be available, look at the tenant at the front. If its oldest waiter fits, grant it, and move the tenant to the back of the ring, or out of it if it has no more waiters. Repeat. If that waiter does not fit, stop: nobody overtakes it.
- **Rejection.** A call that would exceed `MaxQueuePerTenant` waiters for its tenant throws `LimiterRejectedException`. A waiter that has waited `MaxWait`, measured by `time`, gets `TimeoutException`. A cancelled one gets `OperationCanceledException` with the caller's token. Argument errors, including a weight below 1 or above `TotalPermits`, throw argument exceptions.
- **Races.** A waiter that is granted, cancelled and timed out at the same moment gets exactly one of those outcomes, and no permit is ever lost or duplicated. When a waiter leaves the queue, the waiters behind it are granted at once if they now fit.
- **Isolation.** Callers' continuations and cancellation callbacks never run inside the limiter's lock, nor inline in another caller's `Dispose`.
- **Disposal.** `DisposeAsync` fails all waiters and later calls with `ObjectDisposedException`, then completes once every lease has been returned. It may be called more than once.
- **Speed.** 1,000,000 uncontended acquire and dispose pairs take under 1 s. Cancelling 100,000 queued waiters, in any order, takes under 2 s.

---

Return the thirteen files now.