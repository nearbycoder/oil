# Run with -n to consume all records through inputs.
reduce inputs as $event (
  {requests: 0, tagged: 0, paths: {}};
  .requests += 1
  | .tagged += (if ($event.tags | length) > 0 then 1 else 0 end)
  | .paths[$event.path] += 1
)
