from src.domain.contract import Parameters


def test_parameters_default_to_representative_sampling():
    params = Parameters()
    assert params.fuzziness == 2.0
    assert params.sampling_policy == "representative_first"
    assert params.validation_sample_size is None
    assert params.sampling_policy_value() == "representative_first"


def test_legacy_parameter_payload_without_sampling_fields_still_validates():
    params = Parameters.model_validate({"fuzziness": 2.0})
    assert params.sampling_policy == "representative_first"


def test_proportional_policy_accepted():
    params = Parameters.model_validate({"sampling_policy": "proportional",
                                        "validation_sample_size": 40})
    assert params.sampling_policy_value() == "proportional"
    assert params.validation_sample_size == 40


def test_unknown_policy_rejected():
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Parameters.model_validate({"sampling_policy": "wildcard"})
