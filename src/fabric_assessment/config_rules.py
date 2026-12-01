"""YAML-based configuration and rule profiles for customizable assessments."""

import yaml
from dataclasses import dataclass
from typing import Dict, List, Optional, Any
from enum import Enum


class RuleSeverity(Enum):
    """Rule violation severity levels."""
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class RuleThreshold:
    """Threshold configuration for a specific check."""
    check_name: str
    parameter: str
    value: Any
    severity: RuleSeverity = RuleSeverity.WARNING


@dataclass
class ComplianceProfile:
    """Named collection of rules for a customer or environment."""
    name: str
    description: str
    thresholds: List[RuleThreshold]
    enabled_checks: List[str]
    naming_conventions: Dict[str, str]  # e.g., {"workspace": "^[A-Za-z]{3}-", "capacity": "..."}
    metadata: Dict[str, str]  # Tags, environment, etc.


class ConfigRulesEngine:
    """Load and apply YAML-based rule profiles."""
    
    def __init__(self):
        self.profiles: Dict[str, ComplianceProfile] = {}
        self.active_profile: Optional[ComplianceProfile] = None
    
    def load_from_yaml(self, yaml_content: str) -> ComplianceProfile:
        """Parse YAML rule profile."""
        data = yaml.safe_load(yaml_content)
        
        if not data or 'profile' not in data:
            raise ValueError("YAML must contain 'profile' section")
        
        profile_data = data['profile']
        name = profile_data.get('name', 'default')
        description = profile_data.get('description', '')
        enabled_checks = profile_data.get('enabled_checks', [])
        naming_conventions = profile_data.get('naming_conventions', {})
        metadata = profile_data.get('metadata', {})
        
        thresholds = []
        for threshold_data in profile_data.get('thresholds', []):
            severity_str = threshold_data.get('severity', 'warning').lower()
            try:
                severity = RuleSeverity[severity_str.upper()]
            except KeyError:
                severity = RuleSeverity.WARNING
            
            threshold = RuleThreshold(
                check_name=threshold_data['check'],
                parameter=threshold_data['parameter'],
                value=threshold_data['value'],
                severity=severity
            )
            thresholds.append(threshold)
        
        profile = ComplianceProfile(
            name=name,
            description=description,
            thresholds=thresholds,
            enabled_checks=enabled_checks,
            naming_conventions=naming_conventions,
            metadata=metadata
        )
        
        self.profiles[name] = profile
        return profile
    
    def load_from_file(self, yaml_path: str) -> ComplianceProfile:
        """Load profile from YAML file."""
        with open(yaml_path, 'r') as f:
            return self.load_from_yaml(f.read())
    
    def activate_profile(self, profile_name: str) -> bool:
        """Activate a profile for checks."""
        if profile_name not in self.profiles:
            return False
        
        self.active_profile = self.profiles[profile_name]
        return True
    
    def get_threshold(self, check_name: str, parameter: str) -> Optional[Any]:
        """Get threshold value for a check parameter."""
        if not self.active_profile:
            return None
        
        for threshold in self.active_profile.thresholds:
            if (threshold.check_name == check_name and 
                threshold.parameter == parameter):
                return threshold.value
        
        return None
    
    def get_threshold_with_severity(self, check_name: str, 
                                   parameter: str) -> Optional[tuple]:
        """Get threshold value and severity."""
        if not self.active_profile:
            return None
        
        for threshold in self.active_profile.thresholds:
            if (threshold.check_name == check_name and 
                threshold.parameter == parameter):
                return (threshold.value, threshold.severity)
        
        return None
    
    def is_check_enabled(self, check_name: str) -> bool:
        """Check if a specific check is enabled in active profile."""
        if not self.active_profile:
            return True  # Default: all enabled
        
        if not self.active_profile.enabled_checks:
            return True
        
        return check_name in self.active_profile.enabled_checks
    
    def validate_naming_convention(self, entity_type: str, name: str) -> bool:
        """Validate entity name against naming convention."""
        if not self.active_profile:
            return True
        
        pattern = self.active_profile.naming_conventions.get(entity_type)
        if not pattern:
            return True
        
        import re
        return bool(re.match(pattern, name))
    
    def get_naming_convention_error(self, entity_type: str, name: str) -> Optional[str]:
        """Get human-readable naming convention error."""
        if not self.active_profile:
            return None
        
        pattern = self.active_profile.naming_conventions.get(entity_type)
        if not pattern:
            return None
        
        import re
        if not re.match(pattern, name):
            return f"'{name}' does not match pattern '{pattern}' for {entity_type}"
        
        return None
    
    def get_active_profile_info(self) -> Optional[Dict[str, Any]]:
        """Get info about active profile."""
        if not self.active_profile:
            return None
        
        return {
            'name': self.active_profile.name,
            'description': self.active_profile.description,
            'enabled_checks': self.active_profile.enabled_checks,
            'threshold_count': len(self.active_profile.thresholds),
            'metadata': self.active_profile.metadata,
        }


# Example YAML profile template
EXAMPLE_PROFILE = """
profile:
  name: "default"
  description: "Default assessment profile"
  
  # Which checks to run
  enabled_checks:
    - capacity
    - workspaces
    - security
    - connectivity
    - governance
  
  # Custom thresholds per check
  thresholds:
    - check: capacity
      parameter: max_admin_count
      value: 5
      severity: warning
    
    - check: workspaces
      parameter: inactive_days
      value: 90
      severity: info
    
    - check: security
      parameter: max_workspace_admins
      value: 10
      severity: critical
  
  # Naming conventions (regex)
  naming_conventions:
    workspace: "^[a-z0-9\\-]{3,50}$"
    capacity: "^[A-Z]{2}[0-9]{3}$"
  
  # Custom metadata
  metadata:
    environment: production
    compliance: PCI
"""
