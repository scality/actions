# actions

Set of GitHub Actions actions used a cross the Scality organization.

## action-crons
Call different workflows running on defined hour with specific arguments.

## actions-docker-upload
Bunch of step to upload an image speed up with `actions@cache`.

## setup-rdma-runner
Set up SoftRoCE on a RHEL-family runner: install the RDMA userspace tools,
load `rdma_rxe`, attach a link to a netdev and check it with an RC ping-pong,
enable io_uring (biziod refuses to start without it), and output the address
to bind RDMA endpoints to.

## start-miniring
Spawn a miniring cluster in the background, wait until it reports readiness,
and record its pid. Stopping it is left to the caller.

## publish-perf-data
Publish a run to [perf-data-hub](https://github.com/scality/perf-data-hub),
authenticated with GitHub OIDC (no secret: the job needs `id-token: write` and
the repository must be on the hub's allowlist), then fetch the run's trend
chart against its comparable history. Outputs the run id and the chart's path.
Building the envelope and showing the chart are left to the caller; see the
[perf-data-hub page on devdocs](https://github.com/scality/devdocs/blob/main/docs/tools/perf-data-hub/README.md).

```yaml
permissions:
  id-token: write
  contents: read

steps:
  - uses: scality/actions/publish-perf-data@<version>
    id: pdh
    with:
      envelope: run.json
      trend-query: metric=perf.put_ops_per_sec&last=20 # optional
      trend-output: perf-trend.png                     # default
  - run: echo "run ${{ steps.pdh.outputs.run-id }}, chart ${{ steps.pdh.outputs.trend-png }}"
```
