# Tailscale role

`tailscale_default_daemon_retired: false` preserves the historical default
daemon behaviour. Set it to `true` only on a host that keeps the package for a
separate managed daemon: the role logs out of the default daemon, then stops,
disables, and masks `tailscaled.service`; it does not start it or run
`tailscale up`.
