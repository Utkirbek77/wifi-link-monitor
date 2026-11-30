# Wi-Fi Link Monitor

Compare two local network conditions, such as Wi-Fi near the router and Wi-Fi through a repeater. The app measures UDP echo loss and timing, then measures TCP download throughput and verifies the payload. It uses Python sockets directly and needs no Python packages or external services.

## Quick start

Use Python 3.9 or newer. From this directory, run:

```sh
python3 monitor.py demo
```

Open http://127.0.0.1:8080 and click **Run link test**. This uses real sockets through the machine's loopback interface. Use **Simulate missing probes** to skip every fifth probe before sending. Amber tiles mark omitted probes and are excluded from the measured loss rate. Pink tiles mark sent probes whose echoes never arrived before the deadline.

## Test two devices on your Wi-Fi

1. Copy this directory to both devices. On Linux Mint, run `hostname -I` and identify the desktop's LAN IPv4 address.
2. Start the receiver on the desktop. Replace the example IP below with its actual LAN address.

   ```sh
   python3 monitor.py receiver --bind 192.168.1.25
   ```

3. Start the dashboard on your MacBook using the same receiver address.

   ```sh
   python3 monitor.py dashboard 192.168.1.25
   ```

4. Open http://127.0.0.1:8080 on the MacBook. Label and run a baseline test near the router, then run another test through the repeater or at a weaker spot. The page keeps a comparison table until it reloads.
5. If the devices cannot reach one another, check the receiver address, Wi-Fi client isolation, and whether the desktop firewall permits TCP and UDP port 5010 from your client. Run the receiver on a trusted LAN. Use `--port` on both commands to select a different socket port, or `--web-port` on the dashboard if 8080 is busy.

## What the protocols demonstrate

| Measurement | How it works | How to interpret it |
|---|---|---|
| UDP echo loss | The client sends numbered datagrams 50 ms apart. The receiver echoes each datagram. The client waits up to one additional second after the final scheduled probe and counts unique matching echoes. | Loss includes missing forward probes and missing return echoes. The app cannot identify the direction from round-trip data. |
| UDP timing | The client uses one monotonic clock to measure send-to-echo round-trip time. Variation is the mean absolute difference between successive received RTT samples in sequence order. | RTT is a two-way application-level measurement. It includes OS scheduling and receiver processing. |
| TCP download | The client opens a stream, sends a four-byte request, reads the receiver's 32-byte digest, and streams an 8 MiB synthetic test payload. The client hashes the stream as it reads it and compares the final digest. | The reported Mbps covers the payload reading and hashing phase, excluding connection setup and the digest header. TCP presents an ordered stream. The digest checks that the received payload matches the sender's data. TCP retransmission counts are outside this app's measurements. |

The browser serves as the interface. The Python dashboard process opens the TCP and UDP measurement sockets. UDP runs first so the TCP transfer does not load the connection during the UDP test. Loopback is for demonstration and testing. Use two devices for real Wi-Fi measurements.

## Agentic AI development record

Codex scoped the socket protocol, implemented the receiver, measurements, and dashboard, and exercised both the normal and simulated paths over loopback. The implementation uses a read loop for the TCP header because one `recv` can return only part of the requested data. It tracks simulated UDP skips separately so a demo gap cannot be reported as measured network loss.

For your presentation, run both modes yourself and describe what a numbered UDP reply identifies, why TCP reads can be partial, and how the digest verifies the received payload. Record your own two-device measurements and observations before submission.
