# What it costs

Written by `python3 tests/wp25_bench.py --record`, with the program at `-O2`, on one core of an Intel(R) Xeon(R) Gold 6146 CPU @ 3.20GHz with Linux 7.0.0-56-generic. The median of 12 times or more, in microseconds.

| What an assistive technology makes the application do | |
| :--- | ---: |
| Answer `Cache.GetItems` for 5,002 things: read the question, write 1.4 MB, and send what the socket takes | 8,993 |
| Take over an update with 1,000 things that have moved, and say so of each | 7,591 |
| Take over a text of 6,000 letters with one more in it, and say what is new | 80 |
| Answer one question: the word at a place of that text | 24 |

`GetItems` is asked once, when a screen reader meets the application. The plan had 2 ms for writing its answer. Writing takes about 3.5; most of the rest is new memory, of which 2 MiB cost 1.6 ms with Nitpick's runtime, and the socket.
Nobody waits for anybody: what the socket doesn't take stays in the queue, and when that is full the connection ends and begins again.

Without an assistive technology all of this is one call when the application starts.

<!-- {"all 5,002 things": 8993.153, "1,000 changes": 7590.759, "a key typed into 6,000 letters": 79.534, "one question": 24.2475} -->
