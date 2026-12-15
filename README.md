# logspan

Reallocates the disk Windows already spends on event logs so that the channel
with the least forensic lookback has the most, solved exactly from the real
64 KiB chunk layout of every log on the machine.

## The problem

Windows sizes each event log channel with a constant. Security, System and
Application get 20 MB, PowerShell gets 15 MB, and most of the remaining
thousand-odd channels get 1 MB. None of those numbers has anything to do with
how fast the channel actually writes.

Measured on the machine this was built on, that constant produces a 1105x
spread in how far back the logs can actually see:

| channel | size | real lookback |
|---|---|---|
| Microsoft-Windows-AAD/Operational | 1.1 MB | 11.4 hours |
| Security | 21.0 MB | 65.1 hours |
| Microsoft-Windows-Storage-Storport/Operational | 18.9 MB | 12598 hours |

Security, the channel every investigation and every detection rule depends on,
retains under three days. A Storport diagnostic log on comparable disk retains
over seventeen months. Nothing rebalances this, so the first question asked
during an incident ("what happened last week?") is answered by whichever log
happened to be quiet.

## What it does

logspan reads the real chunk layout of every .evtx file on the machine, builds
the exact retention curve for each channel, and then reallocates the same total
disk to maximise the lookback of the worst channel.

1. **Measure.** Walk the EVTX container (file header, 64 KiB chunks, records
   laid end to end) and recover every populated chunk with its time span and
   byte count. Chunks are read, not modelled, because the Event Log service
   closes a chunk on a flush timer as well as when it fills, so real occupancy
   is 61.2 KiB of the 63.5 KiB capacity on average and much lower on idle
   channels.
2. **Build the curve.** Windows discards a whole oldest chunk at a time, so
   lookback is a step function of MaxSize with one step per chunk. Inside the
   range the file can witness, the curve is read straight off the artifact.
3. **Allocate.** Maximise the worst channel's lookback at a fixed disk budget,
   subject to the real constraints (MaxSize is a multiple of 64 KiB, minimum
   1 MiB).
4. **Report.** Emit the per channel plan, the wevtutil commands that would
   apply it, and an optimality certificate.

## Why it is interesting

**The optimum is reachable exactly, not approximately.** Every retention curve
is monotone non-decreasing in chunk count, so the feasibility of a target
lookback T is monotone in T. The smallest size reaching T is an exact inversion
of the step function, which makes the whole problem

```
feasible(T)  ==  sum over channels of min_chunks_for(T)  <=  budget chunks
```

and a binary search over the finite set of lookback values the curves can
produce finds the optimum, with a certificate: T* fits and the next achievable
value above it does not. Spare chunks are then handed repeatedly to whichever
channel is currently worst, which is the textbook leximin refinement for
monotone utilities, so the result maximises the worst channel, then the second
worst, and so on.

**The obvious heuristic is not enough.** Sizing each channel in proportion to
its measured write rate is what a competent operator would do, and under a
linear model it equalises retention exactly. It reaches 110.0 hours where the
exact method reaches 168.5, a gap of 1.53x, because the real curves are not
linear: chunk occupancy differs per channel, and the step heights are set by
the arrival pattern rather than by any average.

**The numbers are not extrapolated where it matters.** The reader is checked
against the Event Log service itself. It recovers exactly MaxSize/64KiB chunks
on 83 of the 85 channels that have actually filled and begun discarding.
Shrinking a channel is measured directly from its own trace. Growing one is
credited at that channel's busiest sustained six hour rate, which is pessimistic,
so the headline figure is a floor rather than an average-case hope.

## Architecture

[FigJam board: logspan architecture](https://www.figma.com/board/j6sLNejs0rhcEqvgqI8gGB)

The diagram shows the path from the raw .evtx files and the Event Log service's
own configuration, through the measured retention curves, into the exact
allocator and out to the plan, the certificate and the chart.

```mermaid
graph TD
  A["EVTX chunk layout"] --> B["Retention curve, one step per chunk"]
  B --> C["Exact inversion: smallest MaxSize reaching H hours"]
  C --> D["Binary search over achievable lookback"]
  D --> E{"sum of min sizes fits budget?"}
  E -->|"yes"| F["raise the target"]
  E -->|"no"| G["lower the target"]
  F --> D
  G --> D
  D --> H["T* plus certificate, then leximin refinement"]
```

## Results

![Before vs After](docs/before_after.png)

The metric is the lookback of the worst channel: how far back in time the least
well provisioned log on the machine can still see. The baseline is the machine's
own configuration, 122 channels holding 760.7 MB, where the worst channel sees
11.4 hours. Holding that 760.7 MB fixed and reallocating it exactly raises the
worst channel to 168.5 hours, a factor of 14.81. Security specifically goes from
65.1 hours to 168.5 hours as its MaxSize moves from 21.0 MB to 93.2 MB.

Two other policies are scored on the same curves so the comparison is like for
like. An equal split reaches 23.5 hours. Sizing in proportion to measured write
rate, the heuristic worth beating, reaches 110.0 hours. The exact allocation
beats it by 1.53x.

The right panel shows what this costs. 102 channels shrink and 19 grow: the
surplus lookback sitting on idle diagnostic channels, some of which retain over
a year, is what pays for the left tail. That is the intended trade, and it is
drawn in full rather than hidden behind the headline. 51 of the 122 channels are
sized past the range their current file can witness; those are credited at the
pessimistic sustained rate. Under mean-rate extrapolation instead, the same
budget reaches a floor of 318.4 hours.

## How to run it

```
pip install -r requirements.txt

python demo.py          # full analysis and chart from the shipped snapshot
python tests.py         # self-tests, including a brute-force optimality check
```

`demo.py` reads `data/channels.json`, a snapshot measured on a live Windows 11
machine, so the run reproduces anywhere and the numbers above can be checked.

To analyse your own machine, from an elevated prompt (several channels,
Security among them, are not readable otherwise):

```
python measure.py --note "my workstation"
python demo.py --live
python demo.py --mode mean        # optimistic extrapolation instead
```

`demo.py` prints the wevtutil commands that would apply the plan. It does not
run them. Resizing a channel is an administrative change to a machine's audit
configuration and shrinking one discards events immediately, so that decision
belongs to the operator.

## Example output

A real run, trimmed in the middle:

```
loaded snapshot captured 2026-12-15T20:30:15 (Windows 11 Home Single Language
10.0.26300, 122 channels)

Verification
  channels analysed              122
  saturated (already discarding) 85
  chunk count recovered exactly  83 of 85 saturated channels
  mean measured chunk occupancy  61.2 KiB of 63.5 KiB capacity
  shortest real lookback today   11.4 h  (Microsoft-Windows-AAD/Operational)

Allocation  (budget 760.7 MB, 11606 chunks, mode=sustained)
  policy                  floor (h)    median (h)     disk MB
  Windows default              11.4        5055.0       760.3
  Equal split                  23.5        7628.0       759.6
  Rate proportional           110.0        3907.7       757.1
  logspan exact               168.5        3600.3       760.6

  floor x14.81 versus Windows default, x1.53 versus the best heuristic
  optimality certificate: all checks pass
  channels sized past the measured range: 51 of 122

Plan
channel                                            old MB    new MB  old hours  new hours
Microsoft-Windows-Hyper-V-Compute-Operational       134.2       1.0    49816.0     4576.2
Microsoft-Windows-Privacy-Auditing/Operational      104.9       1.0    85208.5    12794.3
Microsoft-Windows-Kernel-WHEA/Operational            33.6       1.0    22474.3     6529.5
Microsoft-Windows-Storage-Storport/Operational       33.6       1.0    17156.0      611.6
System                                               21.0       1.6     2955.2      174.6
Application                                          21.0       1.7     1701.5      175.5
  ...
Microsoft-Windows-WMI-Activity/Operational            1.1      12.5       19.3      168.8
Microsoft-Windows-AAD/Operational                     1.1      15.8       11.4      168.8
Security                                             21.0      93.2       65.1      168.5
Windows PowerShell                                   15.7     265.4       30.2      168.5

102 channels shrink, 19 grow, 1 unchanged

Commands to apply (121 channels change, not run by this tool):
  wevtutil sl "Microsoft-Windows-Hyper-V-Compute-Operational" /ms:1048576
  wevtutil sl "Microsoft-Windows-Privacy-Auditing/Operational" /ms:1048576
  ... 117 more

wrote docs/before_after.png
wrote docs/results.json
```

Self-tests:

```
logspan self-tests on 122 measured channels
  pass  retention curves are monotone
  pass  size inversion is tight
  pass  every channel has a populated curve
  pass  occupancy within chunk capacity
  pass  allocation matches brute force
  pass  optimality certificate passes
  pass  budget respected

all tests passed
```

`allocation matches brute force` enumerates every legal allocation of a small
budget across four real channels and checks that the exhaustive best floor
equals the one the allocator reports.

## Layout

```
logspan/evtx.py        EVTX container reader, real chunk layout
logspan/retention.py   measured retention curves and exact size inversion
logspan/allocate.py    max-min allocator, certificate, leximin refinement
logspan/baselines.py   policies to compare against, including rate proportional
logspan/collect.py     gather channels from a live machine
logspan/snapshot.py    save and reload a measurement
logspan/apply.py       plan rendering and wevtutil command generation
logspan/chart.py       before and after figure
measure.py             re-measure this machine
demo.py                full run
tests.py               self-tests
data/channels.json     measured snapshot, 122 channels
```
