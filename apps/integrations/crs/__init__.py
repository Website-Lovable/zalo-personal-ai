"""Lead connector to the owner's CRS (customer relationship system).

The reply model summarises the contact's need inside the normal reply call (no extra LLM
call); plain code here reads the phone number, de-duplicates by phone, pushes the lead to the
tenant's CRS through a pluggable adapter and tells the owner. Off by default.
"""
