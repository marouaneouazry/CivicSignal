package ma.civicsignal.authservice.repository;

import java.util.Optional;
import java.util.UUID;
import ma.civicsignal.authservice.entity.Role;
import ma.civicsignal.authservice.entity.RoleName;
import org.springframework.data.repository.Repository;

public interface RoleRepository extends Repository<Role, UUID> {
    Optional<Role> findByName(RoleName name);
}
