select region_key, name, region_type, description
from {{ ref('regions') }}
