### Changed
- ci: an image scan that loses its connection to the registry is tried again, up to
  three times, instead of failing the whole run

### Fixed
- images: the API, Dagster, Airflow and DBOS images no longer carry the package
  installer's download cache in a hidden layer, so they are smaller to download
