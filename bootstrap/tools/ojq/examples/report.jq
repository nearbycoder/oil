# Count paths and keep the original order of each path's visitors.
group_by(.path) | map({path: .[0].path, count: length, visitors: map(.user.name)})
